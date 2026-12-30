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
     *  groups it has none of are dimmed. `here` ({counts, total, name}): the
     *  same for the one image on screen, when nothing is selected. */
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
            icon(collapsed ? "chevR" : "chevD", 10), h("span", null, meta.title || meta.column)),
            h("button.sm-emb-legend-all", { type: "button", "data-tip": anyHidden ? "Show every group" : "Hide every group",
                "aria-label": anyHidden ? "Show every group" : "Hide every group",
                onclick: () => o.onAll && o.onAll(anyHidden ? [] : codes) }, icon(anyHidden ? "eyeOff" : "eye", 13)));
        legend.append(head);
        const picked = o.sel && o.sel.total > 0 ? o.sel : null;
        const sel = picked || (o.here && o.here.total > 0 ? o.here : null);
        legend.classList.toggle("has-sel", Boolean(sel));
        if (sel && !picked) legend.append(h("div.sm-emb-legend-sel", null, h("strong", { "data-tip": sel.name }, sel.name),
            h("span", null, " · " + fmt(sel.total) + " cells")));
        if (picked) legend.append(h("div.sm-emb-legend-sel", null, h("strong", null, fmt(sel.total) + " selected"),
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
            // A colour of the page's own may name its cells without a value (`missingLabel`: "No gate").
            const name = code === MISSING ? meta.missingLabel || "No value" : (meta.says || {})[meta.categories[code]] || meta.categories[code];
            const all = code === MISSING ? meta.missing : (meta.counts ? meta.counts[code] : 0);
            const inSel = sel ? sel.counts[code === MISSING ? meta.categories.length : code] || 0 : 0;
            const count = sel ? inSel : all;
            const color = code === MISSING ? (o.glass ? "#78829a" : "#c9ced8") : meta.colors[code];
            const off = hidden.has(code);
            const empty = sel && !inSel;
            list.append(h("div.sm-emb-legend-row" + (off ? ".is-off" : "") + (empty ? ".is-empty" : ""), { role: "option",
                "aria-selected": String(!off), "data-code": String(code),
                title: sel ? name + ": " + fmt(inSel) + " of the " + fmt(sel.total) + (picked ? " selected, " : " in " + sel.name + ", ")
                    + fmt(all) + " in all" : name },
            pick && code !== MISSING ? swatchPicker(legend, color, name, (hex) => o.onColor(code, hex))
                : h("span.sm-emb-swatch", { style: { background: color } }), h("span.sm-emb-legend-name", null, name,
                // A cluster no type fits keeps its id alone, as on the heatmap.
                nameOf && code !== MISSING && !/^unknown$/i.test((nameOf(name) || {}).name || "") ? N.tag(nameOf(name), { focusable: false }) : null),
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
        { label: "Olive", hex: "#9f9728" }, { label: "Gray", hex: "#606060" }, { label: "Red", hex: "#d62728" },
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
        /** One pair of cell types of an interaction or distance step on one image, as the step scored it
         *  (server/pairs.py): `flag` per cell, partner `count`s or distances (`value`, `near`) and the lines
         *  (`pairs`, row pairs), the lines touching `box` [x0, y0, x1, y1] when given. */
        pair(cell, image, spec, box, stamp) {
            const q = "image=" + encodeURIComponent(image || "") + "&from=" + encodeURIComponent(spec.from || "")
                + "&to=" + encodeURIComponent(spec.to || "") + "&lines=" + (spec.links ? "1" : "0")
                + (box ? "&box=" + box.map((v) => v.toPrecision(7)).join(",") : "");
            const path = this.nb + "/cells/" + encodeURIComponent(cell) + "/pair.bin?" + q;
            return this.cached(this.key + "|pair|" + cell + "|" + q, stamp, () => this.bin(path));
        }
        /** Where a pair meets on one image, or a type gathers along an edge (server/places.py, scimapPlaces.js). */
        places(cell, image, key, stamp) {
            const q = "image=" + encodeURIComponent(image || "") + "&key=" + encodeURIComponent(key || "");
            const path = this.nb + "/cells/" + encodeURIComponent(cell) + "/places.bin?" + q;
            return this.cached(this.key + "|places|" + cell + "|" + q, stamp, () => this.bin(path));
        }
        /** One marker of a Cell polarization step on one image (server/polar.py): the rows that carry a vector
         *  and four bytes each (scimapPolar.js), the target rows. */
        polar(cell, image, spec, stamp) {
            const q = "image=" + encodeURIComponent(image || "") + "&marker=" + encodeURIComponent(spec.marker || "")
                + "&from=" + encodeURIComponent(spec.from || "") + "&to=" + encodeURIComponent(spec.to || "");
            const path = this.nb + "/cells/" + encodeURIComponent(cell) + "/polar.bin?" + q;
            return this.cached(this.key + "|polar|" + cell + "|" + q, stamp, () => this.bin(path));
        }
        /** One cell's exact polarization numbers, for the hover card. */
        polarCell(cell, image, spec, row) {
            const q = "image=" + encodeURIComponent(image || "") + "&marker=" + encodeURIComponent(spec.marker || "")
                + "&from=" + encodeURIComponent(spec.from || "") + "&to=" + encodeURIComponent(spec.to || "") + "&row=" + row;
            return this.json(this.nb + "/cells/" + encodeURIComponent(cell) + "/polar/cell?" + q);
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

    /** Where every scrolling box above `node` (and the page) stands, and a function that puts them back:
     *  leaving fullscreen returns to the spot it was entered from. */
    function scrollSpot(node) {
        const spots = [];
        for (let el = node && node.parentElement; el; el = el.parentElement) {
            if (el.scrollHeight > el.clientHeight || el.scrollWidth > el.clientWidth) spots.push([el, el.scrollTop, el.scrollLeft]);
        }
        const wx = window.scrollX, wy = window.scrollY;
        const back = () => {
            spots.forEach(([el, top, left]) => { if (el.isConnected) { el.scrollTop = top; el.scrollLeft = left; } });
            if (window.scrollX !== wx || window.scrollY !== wy) window.scrollTo(wx, wy);
        };
        // Once now and once after the plot has been laid out again at its own size.
        return () => { back(); requestAnimationFrame(() => { back(); requestAnimationFrame(back); }); };
    }

    //: The lightness (relative luminance) a pair's distance colour starts at over an image.
    const LIFT_LUMINANCE = 0.11;

    function luminance(hex) {
        const n = parseInt(String(hex).slice(1, 7), 16);
        const lin = (c) => { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
        return 0.2126 * lin((n >> 16) & 255) + 0.7152 * lin((n >> 8) & 255) + 0.0722 * lin(n & 255);
    }

    /** A map at one lightness throughout (Near to far: red near, blue far) has no dark start to cut: cutting
     *  it at LIFT_LUMINANCE dropped its red and purple and left only the far blue. server/pairs.py `evenly_lit`. */
    function evenlyLit(stops) {
        const lum = stops.map(luminance);
        const lo = Math.min(...lum), hi = Math.max(...lum);
        return lo >= LIFT_LUMINANCE / 2 && hi < 2 * lo;
    }

    let colorProbe = null;
    /** Any CSS colour as `{rgb: [r, g, b], a}`. */
    function colorOf(str) {
        if (!colorProbe) colorProbe = document.createElement("canvas").getContext("2d");
        colorProbe.fillStyle = "#000000";
        colorProbe.fillStyle = String(str);
        const v = colorProbe.fillStyle;
        if (v[0] === "#") { const n = parseInt(v.slice(1, 7), 16); return { rgb: [(n >> 16) & 255, (n >> 8) & 255, n & 255], a: 1 }; }
        const m = v.match(/[\d.]+/g) || [0, 0, 0];
        return { rgb: [Number(m[0]), Number(m[1]), Number(m[2])], a: m[3] !== undefined ? Number(m[3]) : 1 };
    }

    function rgbHex(rgb) {
        return "#" + rgb.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");
    }

    /** One PDF page `wPt` x `hPt` points holding `canvas` as an RGB image: deflated (lossless) where the browser
     *  can compress, else a JPEG at high quality. Written here: the page has no PDF library. */
    async function pdfOf(canvas, wPt, hPt) {
        const pw = canvas.width, ph = canvas.height;
        let body, filter;
        if (typeof CompressionStream === "function") {
            const rgba = canvas.getContext("2d").getImageData(0, 0, pw, ph).data;
            const rgb = new Uint8Array(pw * ph * 3);
            for (let i = 0, o = 0; i < rgba.length; i += 4, o += 3) { rgb[o] = rgba[i]; rgb[o + 1] = rgba[i + 1]; rgb[o + 2] = rgba[i + 2]; }
            const stream = new Blob([rgb]).stream().pipeThrough(new CompressionStream("deflate"));
            body = new Uint8Array(await new Response(stream).arrayBuffer());
            filter = "/FlateDecode";
        } else {
            const jpg = await new Promise((resolve) => canvas.toBlob((blob) => resolve(blob), "image/jpeg", 0.95));
            body = new Uint8Array(await jpg.arrayBuffer());
            filter = "/DCTDecode";
        }
        const enc = new TextEncoder();
        const parts = [];
        const offsets = [];
        let size = 0;
        const put = (chunk) => { const b = typeof chunk === "string" ? enc.encode(chunk) : chunk; parts.push(b); size += b.length; };
        const obj = (n, text, stream) => {
            offsets[n] = size;
            put(n + " 0 obj\n" + text);
            if (stream) { put("\nstream\n"); put(stream); put("\nendstream"); }
            put("\nendobj\n");
        };
        const W = wPt.toFixed(2), H = hPt.toFixed(2);
        const content = enc.encode("q " + W + " 0 0 " + H + " 0 0 cm /Im0 Do Q");
        put("%PDF-1.4\n%\u00e2\u00e3\n");
        obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
        obj(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
        obj(3, "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 " + W + " " + H + "] /Resources << /XObject << /Im0 4 0 R >> >> /Contents 5 0 R >>");
        obj(4, "<< /Type /XObject /Subtype /Image /Width " + pw + " /Height " + ph + " /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter "
            + filter + " /Length " + body.length + " >>", body);
        obj(5, "<< /Length " + content.length + " >>", content);
        const xref = size;
        put("xref\n0 6\n0000000000 65535 f \n" + offsets.slice(1).map((o) => String(o).padStart(10, "0") + " 00000 n \n").join(""));
        put("trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n" + xref + "\n%%EOF\n");
        return new Blob(parts, { type: "application/pdf" });
    }

    /** A colour map's stops from the first one light enough to read on a dark image (at least three kept). */
    function lighterStops(stops) {
        if (evenlyLit(stops)) return CM() && CM().lit ? CM().lit(stops) : stops;
        let k = 0;
        while (k < stops.length - 3 && luminance(stops[k]) < LIFT_LUMINANCE) k += 1;
        return stops.slice(k);
    }

    /** The dots a pair is about (drawn at `alpha` or over) are larger and over the rest, the rarer the larger, up
     *  to twice: at a cell's own size 200 CD8 T cells among 6,700 could not be found on the image. */
    function pairLift(rgba, n, alpha) {
        let k = 0;
        for (let i = 3; i < 4 * n; i += 4) if (rgba[i] >= alpha) k += 1;
        return { lift: k ? Math.max(1, Math.min(2, 0.6 * Math.sqrt(n / k))) : 1, liftAt: (alpha - 0.5) / 255 };
    }

    /** 256 RGB entries spread evenly over `stops` (scimapColormaps.js `lut`, for any stops). */
    function lutOf(stops) {
        const points = stops.map((s) => { const n = parseInt(String(s).slice(1, 7), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; });
        const out = new Uint8Array(256 * 3);
        for (let i = 0; i < 256; i += 1) {
            const at = (i / 255) * (points.length - 1);
            const a = Math.min(points.length - 2, Math.floor(at));
            const f = at - a;
            for (let c = 0; c < 3; c += 1) out[3 * i + c] = Math.round(points[a][c] + (points[a + 1][c] - points[a][c]) * f);
        }
        return out;
    }

    /** Round values between `lo` and `hi` for a linear legend: a 1, 2 or 5 step giving two to four ticks. */
    function linearTicks(lo, hi) {
        if (!(hi > lo)) return [];
        const raw = (hi - lo) / 3;
        const p = Math.pow(10, Math.floor(Math.log10(raw)));
        const step = [1, 2, 5, 10].map((m) => m * p).find((s) => s >= raw) || 10 * p;
        const out = [];
        for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Number(v.toPrecision(6)));
        return out;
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
    /** Cell polarization over the image: the marker apart from its green neighbors, where they meet white. */
    const POLAR_COLORS = { nuclear: "#3d7bff", toward: "#22e07a", marker: "#ff5ad0" };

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

    // -- a pair of cell types (`scatter.pair`) -----------------------------------------------------------------

    // Flags of server/pairs.py: the cell is of the From type, of the To type, has a partner as From, as To.
    const P_FROM = 1, P_TO = 2, P_FROM_WITH = 4, P_TO_WITH = 8;
    // Links are drawn once they can be told apart: at most this many on screen, at least this long (CSS px).
    const LINKS_MOST = 30000;
    const LINKS_SHORTEST = 2.5;
    //: Line pixels per plot pixel past which the links are a mesh (shown once zoomed in), and up to which they
    //: are drawn at full strength.
    const LINKS_INK = 0.25;
    const LINKS_INK_FULL = 0.06;
    // The density surface's bins across the image, its blur (in bins) and the share of its peak it starts at.
    const DENSITY_BINS = 110;
    const DENSITY_SIGMA = 1.6;
    const DENSITY_FROM = 0.12;
    //: A distance pair's Near within when the view sets none (server/views.py NEAR_DEFAULT).
    const NEAR_DEFAULT = 20;
    // Under a pair the image steps back (owner, 2026-12-11): to 55% under the cell types, 38% under distances.
    const PAIR_IMAGE = 0.55;
    /** Under Cell polarization's arrows: bright enough to see the stain an arrow stands for. */
    const POLAR_IMAGE = 0.85;
    // A cell with none of the other type near, on the dark image: a From cell (what is asked about) is seen and as
    // large as one that has, a To cell stays a tint.
    const PAIR_PALE_FROM = 0.75;
    const PAIR_PALE_TO = 0.45;
    const PAIR_IMAGE_DISTANCE = 0.38;
    //: A distance pair's To cells, against the From cells' full strength.
    const PAIR_TO_ALPHA = 0.5;
    const DENSITY_STOPS = [[255, 237, 160], [254, 178, 76], [240, 59, 32], [189, 0, 38]];

    /** A distance pair's density counts (owner, 2026-12-22): 1 for each From cell (flag bit 1) whose nearest To is
     *  at most `near` away, else 0. `near` is in µm when the distances can be read in µm (`um_per_unit`), else in
     *  their own unit. server/pairs.py `near_count` is the same rule. */
    function nearCounts(meta, flag, value, near) {
        if (!flag || !value) return null;
        const per = Number(meta && meta.um_per_unit) > 0 ? Number(meta.um_per_unit) : 0;
        const cut = per ? near / per : near;
        const out = new Uint16Array(flag.length);
        for (let i = 0; i < flag.length; i += 1) if ((flag[i] & 1) && value[i] <= cut) out[i] = 1;
        return out;
    }

    /** Neighbor pairs per area: each cell's partner count (the edges it is the From end of) summed in bins,
     *  blurred, one hue from clear to deep red. `{image, x0, y0, bin, nx, ny, peak}` or null. */
    function densitySurface(xy, n, extent, counts) {
        const [x0, x1, y0, y1] = extent;
        const span = Math.max(x1 - x0, y1 - y0);
        if (!(span > 0) || !counts || !n) return null;
        const bin = span / DENSITY_BINS;
        const nx = Math.max(1, Math.ceil((x1 - x0) / bin) + 1);
        const ny = Math.max(1, Math.ceil((y1 - y0) / bin) + 1);
        const sum = new Float32Array(nx * ny);
        let any = 0;
        for (let i = 0, p = 0; i < n; i += 1, p += 2) {
            const c = counts[i];
            if (!c) continue;
            const x = xy[p], y = xy[p + 1];
            if (!(x === x) || !(y === y)) continue;
            sum[Math.min(ny - 1, Math.floor((y - y0) / bin)) * nx + Math.min(nx - 1, Math.floor((x - x0) / bin))] += c;
            any += c;
        }
        if (!any) return null;
        const s = blur(sum, nx, ny, DENSITY_SIGMA);
        // blur's kernel is not normalised (a Hotspots map divides two blurs, which cancels it): a count must keep
        // its total, so divide by the kernel's sum, once per axis.
        let k = 0;
        const r = Math.max(1, Math.ceil(DENSITY_SIGMA * 3));
        for (let i = -r; i <= r; i += 1) k += Math.exp(-(i * i) / (2 * DENSITY_SIGMA * DENSITY_SIGMA));
        const norm = k * k;
        let peak = 0;
        for (let j = 0; j < s.length; j += 1) {
            s[j] /= norm;
            if (s[j] > peak) peak = s[j];
        }
        return { grid: s, image: null, x0, y0, bin, nx, ny, peak };
    }

    /** The density surface's picture for a range of its values (`lo`, `hi`, summed and blurred counts): clear
     *  under `lo`, deepest red from `hi` up. By default DENSITY_FROM of the peak to the peak. */
    function densityImage(surface, lo, hi) {
        const { grid, nx, ny } = surface;
        const span = hi > lo ? hi - lo : 1;
        const canvas = document.createElement("canvas");
        canvas.width = nx;
        canvas.height = ny;
        const g = canvas.getContext("2d");
        const img = g.createImageData(nx, ny);
        for (let j = 0; j < nx * ny; j += 1) {
            const v = grid[j];
            if (!(v > 0) || v < lo) continue;
            const u = Math.min(1, (v - lo) / span);
            const at = u * (DENSITY_STOPS.length - 1);
            const k = Math.min(DENSITY_STOPS.length - 2, Math.floor(at));
            const f = at - k;
            const a = DENSITY_STOPS[k], b = DENSITY_STOPS[k + 1];
            const q = j * 4;
            img.data[q] = Math.round(a[0] + (b[0] - a[0]) * f);
            img.data[q + 1] = Math.round(a[1] + (b[1] - a[1]) * f);
            img.data[q + 2] = Math.round(a[2] + (b[2] - a[2]) * f);
            img.data[q + 3] = Math.round(255 * (0.25 + 0.6 * u));
        }
        g.putImageData(img, 0, 0);
        return canvas;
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

    /** A view's own color that is no column as it stands, with what to call it (`scatter.color_title`). */
    function ownColor(scatter) {
        return scatter && scatter.color && scatter.color_title ? { value: scatter.color, label: scatter.color_title } : null;
    }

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
            this.heatKey = h("div.sm-emb-heatkey.sm-glass", { hidden: true, "aria-label": "Hotspot score: blue low, red high",
                onclick: () => { if (this.heatKey.classList.contains("is-adjustable")) this.toggleHeatPanel(); },
                onkeydown: (e) => { if ((e.key === "Enter" || e.key === " ") && this.heatKey.classList.contains("is-adjustable")) { e.preventDefault(); this.toggleHeatPanel(); } },
                onpointerdown: (e) => { if (this.heatKey.classList.contains("is-adjustable")) e.stopPropagation(); } },
                h("span.sm-emb-heatkey-label", null, "Hotspot score"),
                h("span.sm-emb-heatkey-row", null, h("span", null, "−3"), h("span.sm-emb-heatkey-bar"), h("span", null, "+3")));
            // Cell polarization: what the arrows are, glass, a click opens their sliders (togglePolarPanel).
            this.polarKey = h("div.sm-emb-heatkey.sm-emb-polarkey.sm-glass.is-adjustable", { hidden: true, role: "button", tabindex: "0",
                "data-tip": "Vector scale, opacity and minimum strength",
                onclick: () => this.togglePolarPanel(),
                onkeydown: (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); this.togglePolarPanel(); } },
                onpointerdown: (e) => e.stopPropagation() });
            // Under the selection's own ink, so a lasso is drawn over the ROIs.
            this.roiCanvas = this.o.outlines ? h("canvas.sm-emb-rois", { "aria-hidden": "true" }) : null;
            this.roiButton = this.o.outlines ? h("button.sm-emb-btn.sm-emb-roi-toggle", { type: "button", hidden: true,
                "aria-pressed": String(this.roi.on), "data-tip": "Show or hide the ROI outlines",
                onclick: () => this.setRois(!this.roi.on) }, "ROIs") : null;
            this.card = this.o.inspect ? h("div.sm-emb-inspect", { hidden: true, role: "status" }) : null;
            this.regionChip = h("div.sm-emb-region", { hidden: true });
            this.message = h("div.sm-emb-message", null, "Loading…");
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
                this.roiCanvas, this.overlay, this.heatKey, this.polarKey, this.selectButton, this.rail, this.zoom, this.dock, this.glass ? this.legend : null, this.regionChip,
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
                // Kept to hide on Cell polarization's map (polarBarIcons).
                this.helpButton = help;
                // Read-only, onOpenInViewer opens one cell from the hover card
                // instead (openCell), so the bar does not offer the window.
                // View in tissue reads as one control across the notebook: outlined, the image mark (`.sm-view-tissue`).
                const openViewer = this.o.onOpenInViewer && !this.readOnly ? h("button.sm-emb-btn.sm-view-tissue", { type: "button",
                    "data-tip": "This embedding in a window over the tissue; a selection there shows on the image",
                    onclick: () => this.o.onOpenInViewer(this.handoff()) }, icon("image", 14), h("span.sm-emb-view-word", null, "View in tissue")) : null;
                this.downloadButton = this.iconButton("download", "Download the figure", (e) => this.o.download && this.o.download(e.currentTarget), ".is-box");
                this.keyField = h("span.sm-emb-keyfield", { hidden: true }, this.keySelect);
                // A map that may show its image (`imageToggle`: View data's Spatial): the cells alone or over the
                // image, the one choice every map offers (ScimapTissue.imageChoice): disabled, with why and
                // "Link an image…", on an image with no picture.
                // An Image overlay's spec waits in `overlay_off` while the cells show alone, with what was set on the
                // page (`overlayLocal`: its mask, a colour range), so the image comes back as it was.
                this.imageMode = this.o.imageToggle && window.ScimapUi && window.ScimapTissue && window.ScimapTissue.imageChoice
                    ? window.ScimapTissue.imageChoice({ value: this.scatter && this.scatter.overlay ? "overlay" : "map",
                        onChange: (v) => {
                            // A Tissue map whose step has an Image overlay view: the panel moves to that view.
                            if (this.o.onImageSwitch) { this.o.onImageSwitch(v); return; }
                            const sc = this.scatter || {};
                            const kept = Object.assign({}, sc.overlay || sc.overlay_off || {}, this.overlayLocal || {});
                            const local = this.overlayLocal;
                            this.setScatter(Object.assign({}, sc, v === "overlay" ? { overlay: kept, overlay_off: null }
                                : { overlay: null, overlay_off: kept }));
                            this.overlayLocal = local;
                            if (this.o.onImageMode) this.o.onImageMode(v);
                        } })
                    : null;
                // The image a tissue map shows, picked on the plot (one image for every map).
                this.imageField = h("span.sm-emb-imagefield", { hidden: true });
                // Beside the notebook's plot sidebar (external), how the
                // selection shows, Annotate and Download are the sidebar's. Color
                // by is here alone: the column is the first thing a UMAP is read by.
                // A pair map names its pair where Color by stands: the colours are the pair's (paintPairChip).
                this.colorLabel = h("span.sm-emb-bar-label", null, "Color by");
                // Each side opens its own list of cell types (`onPairPick`); the layers of the pair (`onPairOpt`)
                // sit beside it as switches.
                this.pairChip = h("span.sm-emb-pairchip", { hidden: true });
                this.pairOpts = h("span.sm-emb-pairopts", { hidden: true });
                // Cell polarization: the chip read as a sentence, starting the bar's second row, where the help and
                // the sidebar toggle already sit (owner 2026-12-16: no row of its own; `pairBreak` starts the row).
                this.pairSentence = h("span.sm-emb-pairsentence", { hidden: true });
                this.pairBreak = h("span.sm-emb-bar-break", { hidden: true, "aria-hidden": "true" });
                const imageNodes = this.imageMode ? [this.imageMode.node, this.imageMode.linkNode] : [];
                this.bar = this.external
                    ? h("div.sm-emb-bar.is-lean", null, this.colorLabel, this.colorSelect, this.pairChip, this.pairOpts,
                        this.imageField, ...imageNodes, this.keyField, this.roiButton, this.pairBreak, this.pairSentence, help,
                        h("span.sm-emb-spacer"), openViewer)
                    : h("div.sm-emb-bar", null, this.colorLabel, this.colorSelect, this.pairChip, this.pairOpts,
                        this.imageField, ...imageNodes, this.keyField, this.roiButton, this.modeSeg, this.pairBreak, this.pairSentence,
                        help, h("span.sm-emb-spacer"), openViewer,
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
        /** Over an image a pair's distance colours start where the colour map is light enough to read on a dark
         *  image: its darkest stops are left out (viridis's purple sat on the dimmed image as black). The cells,
         *  the legend and the main viewer (`shareToViewer`'s stops) use the same stops. */
        liftDark() {
            // The view's own spec says there is an image (`overlay`; `overlay_off` on the map), not the image
            // layer, which may arrive after the pair: the legend painted before it stayed dark.
            const overImage = Boolean(this.tissue || (this.scatter && this.scatter.overlay));
            return Boolean(overImage && this.pair && this.pair.meta && this.pair.meta.tool === "distance"
                && this.pair.spec && this.pair.spec.to && this.isContinuous());
        }

        rampLut() {
            const cm = CM();
            if (cm && this.liftDark()) {
                const stops = this.rampStops();
                const key = stops.join(",");
                if (!this.liftedLut || this.liftedLut.key !== key) this.liftedLut = { key, lut: lutOf(stops) };
                return this.liftedLut.lut;
            }
            if (cm) return cm.lut(this.cmapName());
            if (!this.greyLut) {
                this.greyLut = new Uint8Array(256 * 3);
                for (let i = 0; i < 768; i += 1) this.greyLut[i] = Math.floor(i / 3);
            }
            return this.greyLut;
        }

        rampStops() {
            const stops = CM() ? CM().stops(this.cmapName()) : ["#000000", "#ffffff"];
            return this.liftDark() ? lighterStops(stops) : stops;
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
            // Cell polarization: the marker and what it points toward, over the nuclei, so an arrow can be checked
            // against the stain it stands for. The reader's own channels stay until another pair is asked about.
            const asked = this.polarImage(frame);
            if (asked && asked.key !== this.imageState.polar) {
                this.imageState.polar = asked.key;
                return asked.channels;
            }
            // The step's own marker (Distance gradients): its stain comes in with it, and goes when it does.
            const under = this.ownStain(frame), was = this.imageState.under || null;
            this.imageState.under = under;
            if (before.length && (under === was || (!under && !(before.length === 1 && before[0].name === was)))) return before;
            const named = ((this.scatter && this.scatter.overlay && this.scatter.overlay.channels) || [])
                .filter((n) => have.has(n));
            const names = named.length ? named : [frame.nuclear || (frame.channels || [])[0]].filter(Boolean);
            // A marker's own stain under its values (a colour scale on the cells): grey, so the scale is the colour.
            const underScale = named.length === 1 && this.scatter.overlay.legend === "scale";
            return names.slice(0, 6).map((name, k) => ({ name, visible: true,
                color: underScale ? "#d9d9d9" : IMAGE_COLORS[k % IMAGE_COLORS.length] }));
        }

        /** The stain under the step's own marker color, by name; null when the color is something else. */
        ownStain(frame) {
            const ov = ownColor(this.scatter) && this.scatter.overlay;
            const name = ov && ov.legend === "scale" && (ov.channels || []).length === 1 ? ov.channels[0] : null;
            return name && ((frame && frame.channels) || []).includes(name) ? name : null;
        }

        /** The channels a polarization pair is read against, and the pair they are for: `{key, channels}`, or null. */
        polarImage(frame) {
            const spec = this.polarSpec(), have = new Set((frame && frame.channels) || []);
            if (!spec || !spec.marker || !have.has(spec.marker)) return null;
            const to = spec.to !== spec.marker && have.has(spec.to) ? spec.to : null;
            const nuclear = frame.nuclear && frame.nuclear !== spec.marker && frame.nuclear !== to ? frame.nuclear : null;
            return { key: spec.marker + "|" + (to || ""),
                     channels: [[nuclear, POLAR_COLORS.nuclear], [to, POLAR_COLORS.toward], [spec.marker, POLAR_COLORS.marker]]
                         .filter(([name]) => name).map(([name, color]) => ({ name, visible: true, color })) };
        }

        /** Another pair, or another marker of the step's own, asked about on an open image: its own channels. */
        followAsked() {
            if (!this.tissue) return;
            const asked = this.polarImage(this.tissue.frame);
            if ((!asked || asked.key === this.imageState.polar)
                && this.ownStain(this.tissue.frame) === (this.imageState.under || null)) return;
            this.imageState.channels = this.imageChannels(this.tissue.frame);
            this.tissue.setChannels(this.imageState.channels);
            this.channelControls().set(this.tissue.frame, this.imageState.channels);
        }

        /** Open, switch or close the image to match the view and the image chosen. */
        async syncImage() {
            const seq = (this.imageSeq = (this.imageSeq || 0) + 1);
            this.paintImageChoice();
            this.followQuiet();
            if (this.state.info && this.isSpatial() && this.scatter && this.scatter.overlay) this.sayNoPicture(this.picture());
            if (!this.wantsImage() || !this.state.info) { this.closeImage(false); return; }
            const image = this.state.image || "";
            if (this.tissue && this.tissueImage === image) {
                this.followAsked();
                this.tissue.follow();
                return;
            }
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
                this.followQuiet();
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
            // The cells' ids did not match the mask (server/tissue.py `keying_note`): drawn as dots, and said so.
            if (frame.keying_note && this.imageMode) this.flash(frame.keying_note);
            this.gl.setStyle({ floor: IMAGE_DOT_FLOOR, fill: IMAGE_DOT_FILL });
            this.root.classList.add("has-image");
            this.imageState.channels = this.imageChannels(frame);
            this.tissue.setChannels(this.imageState.channels);
            this.channelControls().set(frame, this.imageState.channels);
            this.paintLayerBar();
            this.paintCellsOnImage();
            this.paintPairImage();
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
            if (this.chanUi) this.chanUi.hide();
            if (this.layerBar) this.layerBar.hidden = true;
            if (this.canvas) this.canvas.style.visibility = "";
            if (this.gl) { this.gl.setStyle({ floor: 0, fill: 0 }); this.gl.fit(false); }
            // The dots stepped aside for the mask's outlines: with the image gone they are the cells again (Cell
            // polarization's arrows kept them hidden on the Tissue map, owner 2026-12-16).
            this.placeDots();
        }

        /** The map as drawn now, image included, as a PNG: composed from its canvases (the image's tiles, the
         *  heat surface, the cells, the ROIs, the links and the scale bar), never from the page, so no control
         *  is in it. At the screen's resolution. Resolves to a Blob. */
        exportPng() {
            const out = this.exportCanvas();
            return new Promise((resolve) => out.toBlob((blob) => resolve(blob), "image/png"));
        }

        /** The map as drawn now in `fmt`: png, svg (the picture inside an SVG of the plot's size) or pdf (one page
         *  of the plot's size, the picture lossless). What the Image overlay's downloads give, so each follows
         *  the view on the page (owner, 2026-12-11). Resolves to a Blob. */
        async exportFile(fmt) {
            if (window.ScimapFigureFile) return window.ScimapFigureFile.file(await this.figureModel(), fmt);
            const out = this.exportCanvas();
            const w = this.plot.clientWidth, hgt = this.plot.clientHeight;
            const png = await new Promise((resolve) => out.toBlob((blob) => resolve(blob), "image/png"));
            if (fmt === "svg") {
                const data = await new Promise((resolve) => { const r = new FileReader(); r.onload = () => resolve(r.result); r.readAsDataURL(png); });
                return new Blob(['<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="' + w
                    + '" height="' + hgt + '" viewBox="0 0 ' + w + " " + hgt + '"><image width="' + w + '" height="' + hgt
                    + '" xlink:href="' + data + '"/></svg>'], { type: "image/svg+xml" });
            }
            if (fmt === "pdf") return pdfOf(out, w * 0.75, hgt * 0.75);
            return png;
        }

        /** The map as a figure (scimapFigureFile.js): what the plot draws as one picture (the image, a density
         *  or hotspot surface, the cells, the regions, the links), and over and beside it the scale bar and the
         *  legend as shapes and text, each a layer of its own. The cells and links stay in the picture: as shapes a
         *  whole slide's million cells would make a file no editor opens (owner, 2026-12-11). */
        async figureModel() {
            const w = this.plot.clientWidth, hgt = this.plot.clientHeight;
            const clip = [0, 0, w, hgt];
            const lf = this.links && this.gl ? this.linkFrame(w, hgt) : null;
            const linksDrawn = Boolean(lf && !lf.wait && lf.m);
            const layers = [{ name: "Map", clip, items: [{ t: "image", x: 0, y: 0, w, h: hgt, canvas: this.mapPicture(lf) }] }];
            const bar = this.figureScaleBar(w, hgt);
            if (bar) layers.push({ name: "Scale bar", clip, items: bar });
            const legend = this.figureLegend(w + 20, 14, linksDrawn);
            const withLegend = legend.items.length > 0;
            if (withLegend) layers.push({ name: "Legend", clip: null, items: legend.items });
            return { width: withLegend ? w + 20 + legend.width + 16 : w, height: Math.max(hgt, legend.height + 28),
                     background: "#ffffff", layers };
        }

        /** The plot as drawn now, without its controls, notes or scale bar (the figure draws that as a shape):
         *  composed from its canvases at the screen's resolution, the links drawn in. */
        mapPicture(lf) {
            const w = this.plot.clientWidth, hgt = this.plot.clientHeight;
            const dpr = window.devicePixelRatio || 1;
            const out = document.createElement("canvas");
            out.width = Math.max(1, Math.round(w * dpr));
            out.height = Math.max(1, Math.round(hgt * dpr));
            const g = out.getContext("2d");
            g.fillStyle = this.tissue || this.glass ? "#000" : "#fff";
            g.fillRect(0, 0, out.width, out.height);
            // The cells drawn in this task, so the WebGL canvas still holds them when it is read.
            if (this.gl) this.gl.draw();
            this.paintHeat();
            this.paintRois();
            [this.tissue && this.tissue.canvas(), this.heat || this.places ? this.heatCanvas : null,
             this.canvas && this.canvas.style.visibility !== "hidden" ? this.canvas : null, this.roiCanvas]
                .forEach((c) => { if (c && c.width && c.height) g.drawImage(c, 0, 0, out.width, out.height); });
            if (this.places) {
                g.save();
                g.scale(out.width / w, out.height / hgt);
                this.places.outline(g, true);
                g.restore();
            }
            if (lf && !lf.wait && lf.m) {
                g.save();
                g.scale(out.width / w, out.height / hgt);
                g.lineWidth = 1;
                g.strokeStyle = "rgba(" + lf.color.join(",") + "," + lf.alpha.toFixed(3) + ")";
                g.beginPath();
                for (let k = 0; k < lf.m; k += 4) { g.moveTo(lf.out[k], lf.out[k + 1]); g.lineTo(lf.out[k + 2], lf.out[k + 3]); }
                g.stroke();
                g.restore();
            }
            return out;
        }

        /** The scale bar as on the map: a bar and its length. */
        figureScaleBar(w, hgt) {
            const meta = this.coordMeta || {};
            if (meta.key !== "spatial" || !this.gl) return null;
            const said = this.lengths();
            const scale = this.gl.unitsPerPixel() * said.scale;
            const bar = niceLength(scale * 110);
            const px = bar / scale;
            if (!(px > 8 && isFinite(px))) return null;
            const dark = Boolean(this.glass || this.tissue);
            const left = Boolean(this.tissue);
            const x0 = left ? 16 : w - 16 - px;
            const y0 = hgt - 14;
            const ink = dark ? [255, 255, 255] : [43, 50, 75];
            return [{ t: "rect", x: x0, y: y0 - 3, w: px, h: 3, color: ink, alpha: dark ? 0.9 : 1 },
                { t: "text", x: left ? x0 : x0 + px, y: y0 - 6, text: fmtLength(bar) + " " + said.unit, size: 11.5,
                  color: ink, alpha: dark ? 0.86 : 1, align: left ? "left" : "right", baseline: "bottom" }];
        }

        /** The legend beside the plot, for a figure: what each colour on the map means. A pair says its cells
         *  (with and without a partner, the distance scale, the type measured to, the other cells), then the
         *  density or hotspot key and the links. `{items, width, height}`. */
        figureLegend(x0, y0, linksDrawn) {
            const FF = window.ScimapFigureFile;
            const ink = [29, 35, 52], muted = [102, 112, 133];
            const items = [];
            let y = y0, width = 0;
            const text = (s, size, bold, color, x) => {
                const at = x === undefined ? x0 : x;
                items.push({ t: "text", x: at, y, text: String(s), size, bold, color: color || ink, baseline: "top" });
                width = Math.max(width, at - x0 + FF.measure(s, size, bold));
            };
            const title = (s, sub) => {
                text(s, 11.5, true);
                y += 16;
                if (sub) { text(sub, 9.5, false, muted); y += 14; }
                y += 4;
            };
            const swatch = (label, rgb, alpha, line) => {
                if (line) items.push({ t: "lines", segs: [x0, y + 6, x0 + 12, y + 6], color: rgb, alpha, width: 1.5 });
                else items.push({ t: "dots", xs: [x0 + 5], ys: [y + 6], r: 4.5, color: rgb, alpha });
                text(label, 10, false, ink, x0 + 18);
                y += 16;
            };
            const ramp = (label, stops, lo, hi, ticks) => {
                text(label, 10, false, muted);
                y += 15;
                const rw = 150;
                items.push({ t: "ramp", x: x0, y, w: rw, h: 9, stops });
                y += 12;
                // Ticks whose labels would touch the next one's or an end's are left out.
                const wide = (k) => FF.measure(k.text, 9, false);
                const span = (k) => {
                    const x = x0 + k.at * rw, half = wide(k) / 2;
                    return k.at === 0 ? [x, x + 2 * half] : k.at === 1 ? [x - 2 * half, x] : [x - half, x + half];
                };
                const ends = [{ at: 0, text: lo }, { at: 1, text: hi }];
                const kept = [ends[0]];
                ticks.forEach((k) => {
                    const s = span(k);
                    if (s[0] > span(kept[kept.length - 1])[1] + 4 && s[1] < span(ends[1])[0] - 4) kept.push(k);
                });
                kept.push(ends[1]);
                kept.forEach((k) => {
                    items.push({ t: "rect", x: x0 + k.at * rw - 0.4, y: y - 3, w: 0.8, h: 3, color: muted });
                    items.push({ t: "text", x: x0 + k.at * rw, y: y + 1, text: k.text, size: 9, color: muted,
                                 align: k.at === 0 ? "left" : k.at === 1 ? "right" : "center", baseline: "top" });
                });
                width = Math.max(width, rw);
                y += 18;
            };
            const gap = () => { y += 8; };
            const meta = this.colorMeta;
            const byType = Boolean(meta) && meta.kind === "category";
            const p = this.pair && this.hasPair() ? this.pair : null;
            const spec = p ? p.spec : null;
            const faint = this.tissue || this.glass ? [150, 158, 172] : [211, 217, 226];
            const cats = p ? (p.meta.categories || []).map(String) : [];
            const ownHex = (name) => {
                if (meta && meta.kind === "category" && meta.column === (this.scatter && this.scatter.color)) {
                    const k = meta.categories.map(String).indexOf(String(name));
                    if (k >= 0 && meta.colors[k]) return meta.colors[k];
                }
                const k = cats.indexOf(String(name));
                return (p && p.meta.colors && p.meta.colors[k]) || "#8b93a6";
            };
            const own = (name) => FF.rgbOf(ownHex(name));
            // Colors are placed by the log of the stored value, whatever unit its ticks are in.
            const log1 = (v) => Math.log1p(Math.max(0, v) / this.colorScale());
            const scaleTicks = (lo, hi, log) => (log ? logTicks(lo, hi) : linearTicks(lo, hi)).map((v) => ({
                at: log ? (log1(v) - log1(lo)) / ((log1(hi) - log1(lo)) || 1)
                    : (v - lo) / ((hi - lo) || 1), text: tickText(v) })).filter((k) => k.at > 0.12 && k.at < 0.88);
            if (spec && p.meta.tool === "interaction") {
                const a = spec.from || null, b = spec.to || null;
                title((a || "Every type") + " – " + (b || "Every type"), "Cell–cell interaction");
                [[a, b], [b, a]].forEach(([one, other], i) => {
                    if (!one || (i === 1 && a === b)) return;
                    const pale = !this.tissue ? 0.26 : i === 0 ? PAIR_PALE_FROM : PAIR_PALE_TO;
                    swatch(other ? one + ", next to " + other : one + ", with a neighbor", own(one), 1);
                    swatch(other ? one + ", no " + other + " near" : one + ", no neighbor", own(one), pale);
                });
                swatch("Other cells", faint, 0.5);
            } else if (spec && p.meta.tool === "distance") {
                if (spec.to) {
                    title((spec.from || "Every cell") + " to the nearest " + spec.to, "Spatial distance");
                    const k = this.colorScale();
                    const [lo, hi] = this.colorRange((meta && meta.kind === "number" && meta.range) || p.meta.range || [0, 1]).map((v) => v * k);
                    const log = this.logScale();
                    const digits = Math.abs(hi - lo) >= 100 ? 0 : Math.abs(hi - lo) >= 10 ? 1 : 2;
                    ramp("Distance (" + this.lengths().unit + ") · " + (log ? "log" : "linear") + " scale", this.rampStops(),
                         String(Number(lo.toFixed(digits))), String(Number(hi.toFixed(digits))), scaleTicks(lo, hi, log));
                    swatch(spec.to + " (measured to)", own(spec.to), PAIR_TO_ALPHA);
                } else {
                    title((spec.from || "Every cell") + ": the nearest other type", "Spatial distance");
                    cats.forEach((c) => { if (c !== spec.from) swatch("Nearest: " + c, own(c), 1); });
                }
                swatch("Other cells", faint, 0.5);
            } else if (this.polar) {
                const q = this.polar, m = q.meta, P = window.ScimapPolar;
                const contacts = this.polarContacts();
                const touch = m.direction === "contact";
                const color = contacts ? "contact" : q.spec.color === "toward" && m.tested ? "toward" : "strength";
                const to = m.to || q.spec.to;
                title(m.tested ? m.marker + (q.spec.from ? " in " + q.spec.from : "") + ", " + this.polarToward(to)
                    : "Where " + m.marker + " is gathered in each cell", "Cell polarization");
                const stops = color !== "strength" ? Array.from({ length: 11 }, (_, k) => {
                    const j = Math.round((k / 10) * 255) * 4, l = P.lut(color);
                    return rgbHex([l[j], l[j + 1], l[j + 2]]);
                }) : Array.from({ length: 10 }, (_, k) => {
                    const j = Math.round((k / 9) * 255) * 4, l = P.lut("strength");
                    return rgbHex([l[j], l[j + 1], l[j + 2]]);
                });
                const fig = (v) => String(Number(Number(v).toPrecision(2)));
                if (color === "contact") {
                    const span = m.arc_span || 1;
                    ramp(m.marker + " at the border with " + (to || "the carriers") + ", against the rest of the outline (log2)",
                         stops, "−" + span + " dimmer", "+" + span + " brighter", [{ at: 0.5, text: "0" }]);
                    swatch("Not measured on that side", P.NO_TARGET_RGB, 1);
                } else if (color === "toward") {
                    ramp("Cosine " + this.polarToward(to), stops, "−1 away", "+1 toward", [{ at: 0.5, text: "0" }]);
                    swatch("Not scored: no " + (to || "carrier") + " " + (touch ? "touching" : "near") + " to one side", P.NO_TARGET_RGB, 1);
                } else {
                    ramp(m.marker + " strength", stops, "0", fig(m.strength_max || 1), []);
                }
                if (this.polarLayers().vectors) {
                    // The arrow key: a typical arrow, as drawn.
                    const len = 22;
                    items.push({ t: "lines", segs: [x0, y + 6, x0 + len, y + 6, x0 + len, y + 6, x0 + len - 5, y + 3,
                                                    x0 + len, y + 6, x0 + len - 5, y + 9], color: ink, alpha: 1, width: 1.3 });
                    text(q.level === "field" ? "Mean of the cells in each square" : "One arrow per cell, from the cell", 10, false, ink, x0 + len + 8);
                    y += 16;
                    text("Length: the vector after the cleaning the test does", 9, false, muted);
                    y += 14;
                }
                const min = this.polarNum("min", 0);
                if (min > 0) { text("Cells below strength " + fig(min * (m.strength_max || 1)) + " left out", 9, false, muted); y += 14; }
                if (m.tested && to) swatch("Cells carrying " + to, own(to), 0.5);
                swatch("Other cells", faint, 0.5);
            } else if (this.places && this.places.d) {
                this.places.legend({ title, swatch, ramp, gap, text, line: (s) => { text(s, 10, false); y += 15; } });
            } else if (byType) {
                title(meta.column);
                const hidden = this.hiddenSet();
                meta.categories.forEach((c, k) => { if (!hidden.has(k)) swatch(String(c), FF.rgbOf(meta.colors[k] || "#8b93a6"), 1); });
            } else if (meta && meta.kind) {
                title(meta.column);
                const [lo, hi] = this.colorRange(meta.range).map((v) => v * this.colorScale());
                const log = this.logScale();
                const digits = Math.abs(hi - lo) >= 100 ? 0 : Math.abs(hi - lo) >= 10 ? 1 : 2;
                ramp(log ? "log scale" : "linear scale", this.rampStops(), String(Number(lo.toFixed(digits))), String(Number(hi.toFixed(digits))),
                     log || this.hasPair() ? scaleTicks(lo, hi, log) : []);
            }
            // The density or hotspot key, as its glass key on the map says it.
            const key = this.heat && this.heatKey && !this.heatKey.hidden ? this.heatKey : null;
            if (key) {
                const label = (key.querySelector(".sm-emb-heatkey-label") || {}).textContent || "";
                const ends = Array.from(key.querySelectorAll(".sm-emb-heatkey-row > span")).filter((n) => !n.classList.contains("sm-emb-heatkey-bar"));
                const bar = key.querySelector(".sm-emb-heatkey-bar");
                const paint = bar ? (bar.style.background || getComputedStyle(bar).backgroundImage || "") : "";
                const stops = (paint.match(/#[0-9a-f]{3,8}\b|rgba?\([^)]*\)/gi) || []).map((c) => rgbHex(colorOf(c).rgb));
                if (stops.length) {
                    gap();
                    ramp(label, stops, ends[0] ? ends[0].textContent : "", ends[1] ? ends[1].textContent : "", []);
                }
            }
            if (linksDrawn && spec) {
                gap();
                const r = p.meta.radius;
                swatch(p.meta.tool === "interaction" ? "Neighbor pairs the step counted" + (r ? " (within " + tickText(r * this.lengths().scale) + " " + this.lengths().unit + ")" : "")
                    : "To the nearest " + (spec.to || "cell"), [43, 50, 75], 0.8, true);
            }
            return { items: items.length ? items : [], width, height: y - y0 };
        }

        exportCanvas() {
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
            return out;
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
            const found = this.places ? this.places.metric() : null;
            if (this.placesSpec()) {
                this.nav.set({ images, current: this.state.image, metric: found && found.metric, metricLabel: found ? found.label : "",
                               format: found && found.format });
                return;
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
            const sc = this.scatter || {};
            const ov = Object.assign({}, sc.overlay || sc.overlay_off || {}, this.overlayLocal || {});
            return { mask: ov.mask || "outlines", show: ov.show || "both", links: ov.links || null,
                     edges: ov.edges || null, range: ov.range || null, heat_range: ov.heat_range || null };
        }

        /** How the cells show over the image, set on the viewer (the bottom bar) or in the sidebar: `mask`
         *  (centroids, outlines, filled) or `show` (both, image, overlay). A repaint on the page; the caller keeps
         *  it as the view's (onOverlay). */
        setOverlayOpt(key, value, quiet) {
            if (!["mask", "show", "range", "heat_range"].includes(key)) return;
            this.overlayLocal = Object.assign({}, this.overlayLocal || {}, { [key]: value });
            if (key === "range") {
                // A pair map's colour range (a distance's): the cells and the legend.
                this.paintColors();
                this.paintLegend();
            } else if (key === "heat_range") {
                if (this.pairHeat) this.paintPairHeat();
            } else {
                this.paintCellsOnImage();
                this.paintLayerBar();
            }
            if (!quiet && this.o.onOverlay) this.o.onOverlay(key, value);
        }

        /** A pair map's colour range: the one the person set (`range`), else `fallback` (the data's 1st–99th
         *  percentile), or the one a step's own color comes with (`scatter.color_range`). Other maps keep their own. */
        colorRange(fallback) {
            const own = this.hasPair() ? null : ownColor(this.scatter);
            if (!this.hasPair() && !(own && own.value === this.state.column && this.scatter.color_range)) return fallback;
            const r = own ? this.scatter.color_range : this.overlaySpec().range;
            const lo = r ? Number(r[0]) : NaN, hi = r ? Number(r[1]) : NaN;
            return Number.isFinite(lo) && Number.isFinite(hi) && hi > lo ? [lo, hi] : fallback;
        }

        /** Under a pair map's colour scale: its range, dragged or typed (the main viewer's slider), and a reset. */
        scaleAdjust(meta, log) {
            if (this.scaleSlider && this.scaleSlider.destroy) this.scaleSlider.destroy();
            this.scaleSlider = null;
            if (!this.hasPair() || !window.PlexoraSlider || !this.o.onOverlay) return null;
            const vals = (this.pair && this.pair.value) || this.colorValues;
            let min = Infinity, max = -Infinity;
            if (vals) for (let i = 0; i < vals.length; i += 1) {
                const v = vals[i];
                if (v === v) { if (v < min) min = v; if (v > max) max = v; }
            }
            if (!(max > min)) return null;
            const k = this.colorScale(); // shown in the unit read, kept in the unit stored
            min *= k;
            max *= k;
            const decimals = max - min >= 100 ? 0 : 1;
            const unit = Math.pow(10, decimals);
            min = Math.floor(min * unit) / unit;
            max = Math.ceil(max * unit) / unit;
            const [lo, hi] = this.colorRange(meta.range).map((v) => v * k);
            const keep = (v) => Math.max(min, Math.min(max, v));
            const set = Boolean(this.overlaySpec().range);
            const reset = h("button.sm-emb-scale-reset", { type: "button", "aria-label": "Reset the color range",
                "data-tip": "Back to the 1st–99th percentile", disabled: set ? null : true,
                onclick: () => this.setOverlayOpt("range", null) }, icon("undo", 13));
            this.scaleSlider = new window.PlexoraSlider(null, {
                mode: "range", scale: log && min > 0 ? "log" : "linear", min, max, step: decimals ? 0.1 : 1,
                low: keep(lo), high: keep(hi), decimals, format: (v) => Number(v).toFixed(decimals),
                fitFields: { low: 4, high: 5 }, ariaLabels: ["Color range: lowest", "Color range: highest"],
                onInput: ([a, b]) => {
                    this.overlayLocal = Object.assign({}, this.overlayLocal || {}, { range: [a / k, b / k] });
                    this.paintColors();
                    reset.disabled = false;
                },
                onChange: ([a, b]) => this.setOverlayOpt("range", [a / k, b / k]),
            });
            return h("div.sm-emb-scale-adjust", null, this.scaleSlider.el, reset);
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
            // A piece's own project shows the image; its cells are listed under the image it was cut from.
            const code = this.identity.projects.indexOf(t.frame.cells_project || t.frame.project);
            if (masked && code >= 0 && this.lastRgba) {
                const selected = this.count1() > 0;
                t.setCells(window.ScimapTissue.lookup(this.identity, code, this.pairMask || this.lastRgba, selected ? this.rows : null,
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
                const code = this.identity ? this.identity.projects.indexOf(t.frame.cells_project || t.frame.project) : -1;
                // Outlines or Filled: the mask is each cell at every zoom, the dots never over it.
                hide = ov.show === "image" || (ov.mask !== "centroids" && t.frame.mask && code >= 0);
            }
            // Arrows are drawn in the same canvas: under outlines or fills only the dots step aside.
            const arrows = Boolean(this.polar && this.polarLayers().vectors);
            if (this.gl) this.gl.style.hideDots = arrows && hide;
            const value = hide && !arrows ? "hidden" : "";
            if (this.canvas.style.visibility !== value) this.canvas.style.visibility = value;
            if (arrows && this.gl) this.gl.redraw();
        }

        // -- a pair of cell types (Cell-cell interaction, Spatial distance: `scatter.pair`) ----------------------

        pairSpec() { return (this.scatter && this.scatter.pair) || null; }

        /** Reads the pair the view names on the image shown (server/pairs.py), then paints it: the colours, the
         *  image stepped back, the density, the lines and the pair's numbers. */
        async loadPair() {
            const spec = this.pairSpec();
            const seq = (this.pairSeq = (this.pairSeq || 0) + 1);
            clearTimeout(this.boxTimer);
            // Another pair: a colour range set on the page for the last one goes with it.
            const key = spec ? (spec.from || "") + "|" + (spec.to || "") : "";
            if (this.pairKey !== undefined && key !== this.pairKey) {
                if (this.overlayLocal) { delete this.overlayLocal.range; delete this.overlayLocal.heat_range; }
                this.toggleHeatPanel(false);
            }
            this.pairKey = key;
            if (!spec || !this.state.info || !this.o.cell || (!spec.from && !spec.to)) {
                this.pair = null;
                this.links = null;
                this.paintPair();
                return;
            }
            try {
                const got = await this.data.pair(this.o.cell, this.state.image || "", spec, null, this.state.info.stamp);
                if (seq !== this.pairSeq) return;
                const a = got.arrays;
                this.pair = { spec, meta: got.meta, flag: a.flag, count: a.count || null, value: a.value || null,
                              near: a.near || null };
                this.links = spec.links && a.pairs && a.pairs.length
                    ? { pairs: a.pairs, cut: Boolean(got.meta.cut), total: got.meta.lines || 0, box: null } : null;
            } catch (err) {
                if (seq !== this.pairSeq) return;
                this.pair = null;
                this.links = null;
                this.flash(err.message || "The pair could not be read.");
            }
            this.paintPair();
        }

        paintPair() {
            this.paintPairChip();
            this.paintColors();
            this.paintLegend();
            this.paintPairImage();
            this.loadPairDensity();
            this.paintPairNote();
            this.paintOverlay();
        }

        /** True when the view shows a pair of cell types (one side may be every type). */
        hasPair() {
            const spec = this.pairSpec();
            return Boolean(spec && (spec.from || spec.to));
        }

        /** The pair, named on the plot bar in place of Color by: each type with its notebook colour, each side a
         *  button that opens its list of cell types (`onPairPick`); beside it the pair's layers as switches. */
        paintPairChip() {
            const chip = this.pairChip;
            if (!chip) return;
            if (this.polarSpec()) { this.paintPolarChip(); return; }
            if (this.pairSentence) this.pairSentence.hidden = true;
            if (this.pairBreak) this.pairBreak.hidden = true;
            this.polarBarIcons(false);
            const placed = this.placesSpec();
            const on = Boolean(placed && placed.key) || this.hasPair();
            chip.hidden = !on;
            if (this.colorLabel) this.colorLabel.hidden = on;
            if (this.colorSelect) this.colorSelect.hidden = on;
            chip.textContent = "";
            this.paintPairOpts();
            if (placed) { if (this.places) this.places.paintChip(chip); return; }
            if (!on) return;
            const spec = this.pairSpec();
            const m = (this.pair && this.pair.meta) || {};
            const cats = (m.categories || []).map(String);
            const colors = m.colors || [];
            const distance = (spec.tool || m.tool) === "distance";
            const pick = this.o.onPairPick;
            const side = (key, name, every) => {
                const k = name ? cats.indexOf(String(name)) : -1;
                const dot = h("span.sm-emb-pairchip-dot" + (k < 0 ? ".is-every" : ""));
                if (k >= 0 && colors[k]) dot.style.background = colors[k];
                const label = (key === "from" ? "From: " : "To: ") + (name || every);
                return pick
                    ? h("button.sm-emb-pairchip-side", { type: "button", "aria-haspopup": "dialog", "aria-label": label + ". Change",
                        "data-pair-side": key,
                        "data-tip": key === "from" ? "Change From" : "Change To", onclick: (e) => pick(key, e.currentTarget) },
                        dot, h("span.sm-emb-pairchip-name", null, name || every), icon("chevD", 12))
                    : h("span.sm-emb-pairchip-side", { "aria-label": label }, dot, h("span.sm-emb-pairchip-name", null, name || every));
            };
            chip.append(side("from", spec.from, distance ? "Every cell" : "Every type"), h("span.sm-emb-pairchip-arrow", { "aria-hidden": "true" }, "→"),
                side("to", spec.to, distance ? "Nearest type" : "Every type"));
        }

        /** A pair's layers on the plot bar: Neighbor links and Density (interaction), Nearest links (distance). */
        paintPairOpts() {
            const box = this.pairOpts;
            if (!box) return;
            if (this.polarSpec()) { this.paintPolarOpts(); return; }
            if (this.placesSpec()) { if (this.places) this.places.paintOpts(box); return; }
            box.textContent = "";
            const spec = this.pairSpec();
            const set = this.o.onPairOpt;
            box.hidden = !(spec && set && window.ScimapUi && window.ScimapUi.toggle);
            if (box.hidden) return;
            const interaction = spec.tool === "interaction";
            const one = (key, label, value, tip) => {
                const sw = window.ScimapUi.toggle({ on: value, label, onChange: (v) => set(key, v) });
                return h("label.sm-emb-pairopt", { "data-tip": tip }, sw.node, h("span", null, label));
            };
            box.append(one("links", interaction ? "Neighbor links" : "Nearest links", Boolean(spec.links),
                interaction ? "A line for each neighbor pair the step counted, once the lines can be told apart"
                    : "A line from each cell to the nearest cell of the type measured to"));
            if (interaction) box.append(one("pair_density", "Density", Boolean(spec.density),
                "Neighbor pairs per area under the cells: a count, it follows how crowded the tissue is"));
            else if (spec.to) box.append(one("pair_density", "Density", Boolean(spec.density),
                "Cells within " + (Number(spec.near) > 0 ? Number(spec.near) : NEAR_DEFAULT) + " " + this.nearUnit() + " of the nearest " + spec.to
                    + ", per area: a count, it follows how crowded the tissue is"));
        }

        /** Under a pair the image steps back, so the colours read; as it was once the pair is gone. */
        paintPairImage() {
            if (!this.tissue || !this.tissue.setImageOpacity) return;
            const p = this.pair;
            if (this.polar) { this.tissue.setImageOpacity(POLAR_IMAGE); return; }
            this.tissue.setImageOpacity(!p ? 1 : p.meta.tool === "distance" && p.spec.to ? PAIR_IMAGE_DISTANCE : PAIR_IMAGE);
        }

        /** The colour of every cell for the pair, or null when the pair names no type (the cell types as they are).
         *  Interaction: a cell with a partner of the other type in its own colour, one without as a pale tint,
         *  every other cell faint. Distance: each From cell by its distance to the nearest To cell (or by the type
         *  nearest to it), the To cells in their colour, the rest faint. Also sets the mask's colours
         *  (`pairMask`): the faint cells left to the image. */
        pairColors(n, alpha) {
            const p = this.pair;
            if (!p || !p.flag || p.flag.length !== n) { this.pairMask = null; return null; }
            const meta = this.colorMeta;
            const cats = p.meta.categories || [];
            const own = meta && meta.kind === "category" && meta.column === this.scatter.color
                ? meta.colors.map(hex) : (p.meta.colors || []).map(hex);
            const codes = meta && meta.kind === "category" ? this.colorValues : null;
            const typeOf = (i) => (codes ? codes[i] : -1);
            const rgba = new Uint8Array(n * 4);
            const mask = new Uint8Array(n * 4);
            const faint = this.tissue || this.glass ? [150, 158, 172] : [211, 217, 226];
            const faintAlpha = Math.round(alpha * 0.5);
            const paleFrom = Math.round(alpha * (this.tissue ? PAIR_PALE_FROM : 0.26));
            const paleTo = Math.round(alpha * (this.tissue ? PAIR_PALE_TO : 0.26));
            const put = (o, c, a, onMask) => {
                rgba[o] = c[0]; rgba[o + 1] = c[1]; rgba[o + 2] = c[2]; rgba[o + 3] = a;
                if (onMask) { mask[o] = c[0]; mask[o + 1] = c[1]; mask[o + 2] = c[2]; mask[o + 3] = a; }
            };
            const flag = p.flag;
            const spec = p.spec;
            if (p.meta.tool === "interaction") {
                const fromCode = spec.from ? cats.indexOf(spec.from) : -1;
                const toCode = spec.to ? cats.indexOf(spec.to) : -1;
                for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                    const f = flag[i];
                    const code = typeOf(i);
                    const c = own[code] || own[(f & P_FROM) && fromCode >= 0 ? fromCode : toCode] || faint;
                    if (f & (P_FROM_WITH | P_TO_WITH)) put(o, c, alpha, true);
                    else if ((f & P_FROM) && spec.from) put(o, c, paleFrom, true);
                    else if ((f & P_TO) && spec.to) put(o, c, paleTo, true);
                    else put(o, faint, faintAlpha, false);
                }
            } else {
                const values = p.value;
                const toCode = spec.to ? cats.indexOf(spec.to) : -1;
                const toColor = own[toCode] || [43, 50, 75];
                const log = Boolean(this.scatter && this.scatter.scale === "log");
                const at = log ? (v) => Math.log1p(v > 0 ? v : 0) : (v) => v;
                const range = this.colorRange((meta && meta.kind === "number" && meta.range) || p.meta.range || [0, 1]);
                const lo = at(range[0]);
                const span = at(range[1]) > lo ? at(range[1]) - lo : 1;
                const lut = this.rampLut();
                for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                    const f = flag[i];
                    // The cells measured to, in their colour at half strength: often the many (3,848 epithelial cells
                    // around 452 CD8 T cells on an Orion region), they would hide the colours that are measured.
                    if (spec.to && (f & P_TO)) { put(o, toColor, Math.round(alpha * PAIR_TO_ALPHA), true); continue; }
                    if (f & P_FROM) {
                        if (spec.to) {
                            const v = values[i];
                            if (v === v) {
                                const k = Math.max(0, Math.min(255, Math.round(((at(v) - lo) / span) * 255))) * 3;
                                put(o, [lut[k], lut[k + 1], lut[k + 2]], alpha, true);
                                continue;
                            }
                        } else if (p.near && p.near[i] !== MISSING) {
                            put(o, own[p.near[i]] || faint, alpha, true);
                            continue;
                        }
                    }
                    put(o, faint, faintAlpha, false);
                }
            }
            this.pairMask = mask;
            return rgba;
        }

        /** A distance pair's Near within (`spec.near`), in the unit `nearUnit` names. */
        pairNear() {
            const v = Number(this.pair && this.pair.spec && this.pair.spec.near);
            return v > 0 ? v : NEAR_DEFAULT;
        }

        /** How a stored length is said: `{unit, scale, per}`. µm where the size of a pixel is known, or pixels when the
         *  view's Distances in says so (`scatter.in_px`); `per`: µm in one stored unit, 0 when not known. */
        lengths() {
            const xy = this.coordMeta || {}, m = (this.pair && this.pair.meta) || (this.polar && this.polar.meta) || {};
            const stored = m.unit || xy.unit || (this.scatter && this.scatter.unit) || "px";
            const per = Number(m.um_per_unit || xy.microns_per_unit) || 0;
            if (stored === "µm") return { unit: "µm", scale: 1, per: 1 };
            return per && !(this.scatter && this.scatter.in_px) ? { unit: "µm", scale: per, per } : { unit: stored, scale: 1, per };
        }

        /** What the numbers of the color shown are multiplied by: a distance's follow the unit, no other's do. */
        colorScale() {
            const p = this.pair;
            const pair = p && this.hasPair() && p.meta.tool === "distance" && p.spec.to;
            const own = this.scatter && this.scatter.color_length && this.state.column === this.scatter.color;
            return pair || own ? this.lengths().scale : 1;
        }

        /** The unit Near within is read in: µm when the distances can be (`um_per_unit`), else theirs. */
        nearUnit() {
            const m = (this.pair && this.pair.meta) || {};
            return m.unit === "µm" || Number(m.um_per_unit) > 0 ? "µm" : (m.unit || "px");
        }

        /** The density surface of a pair (`spec.density`), summed and blurred: an interaction's partner counts, a
         *  distance's near cells (`nearCounts`). */
        loadPairDensity() {
            const p = this.pair;
            const distance = Boolean(p && p.meta && p.meta.tool === "distance");
            const counts = !p || !p.spec.density ? null
                : distance ? (p.spec.to ? nearCounts(p.meta, p.flag, p.value, this.pairNear()) : null) : p.count;
            const want = Boolean(counts && this.gl && counts.length === this.gl.n);
            if (!want) {
                if (this.pairHeat) { this.pairHeat = false; this.heat = null; this.heatKey.hidden = true; this.toggleHeatPanel(false); this.paintHeat(); }
                return;
            }
            this.heat = densitySurface(this.gl.xy, this.gl.n, this.gl.extent, counts);
            this.pairHeat = true;
            const said = this.lengths();
            const area = this.heat ? this.heat.bin * this.heat.bin * said.scale * said.scale : 1;
            // Summed counts to the key's unit: pairs per 100 × 100 µm, or per 100 × 100 of the coordinates' own unit
            // (pixels) when their size is not known (per unit area would read 0.0 to 0.0).
            this.heatUnit = 10000 / area;
            this.heatLabel = (distance ? "Near cells per 100 × 100 " : "Neighbor pairs per 100 × 100 ")
                + said.unit;
            this.paintPairHeat();
        }

        /** The density's range in the key's unit: the one the person set (`heat_range`), else DENSITY_FROM of the
         *  peak to the peak. `{lo, hi, most, set}`. */
        pairHeatRange() {
            const most = this.heat ? this.heat.peak * (this.heatUnit || 1) : 0;
            const r = this.overlaySpec().heat_range;
            const lo = r ? Number(r[0]) : NaN, hi = r ? Number(r[1]) : NaN;
            const set = Number.isFinite(lo) && Number.isFinite(hi) && hi > lo;
            return { lo: set ? lo : DENSITY_FROM * most, hi: set ? hi : most, most, set };
        }

        /** The density surface coloured for its range, and its key (glass, a click adjusts the range). */
        paintPairHeat() {
            if (!this.heat) { this.heatKey.hidden = true; this.paintHeat(); return; }
            const r = this.pairHeatRange();
            const unit = this.heatUnit || 1;
            this.heat.image = densityImage(this.heat, r.lo / unit, r.hi / unit);
            const fig = (v) => (v >= 10 ? String(Math.round(v)) : String(Number(v.toPrecision(2))));
            this.paintHeatKey(this.heatLabel, fig(r.lo), fig(r.hi),
                "linear-gradient(90deg, rgba(255,237,160,0.4), #feb24c, #f03b20, #bd0026)", true);
            this.heatKey.hidden = false;
            this.paintHeat();
        }

        /** Over the heat key, glass: the density's colour range, dragged or typed (the main viewer's slider), and
         *  a reset. Open until a press outside or Escape. */
        toggleHeatPanel(force) {
            const open = force === undefined ? !this.heatPanel : force;
            if (!open || !this.pairHeat || !this.heat || !window.PlexoraSlider) {
                if (this.heatSlider && this.heatSlider.destroy) this.heatSlider.destroy();
                if (this.heatPanel) this.heatPanel.remove();
                this.heatPanel = this.heatSlider = null;
                this.heatKey.classList.remove("is-active");
                document.removeEventListener("pointerdown", this.heatOutside, true);
                document.removeEventListener("keydown", this.heatEscape, true);
                return;
            }
            if (this.heatPanel) this.toggleHeatPanel(false);
            const r = this.pairHeatRange();
            const max = r.most >= 10 ? Math.ceil(r.most) : Math.ceil(r.most * 10) / 10;
            const decimals = r.most >= 10 ? 0 : 1;
            const reset = h("button.sm-emb-heatpanel-reset", { type: "button", "aria-label": "Reset the color range",
                "data-tip": "Back to the full range", disabled: r.set ? null : true,
                onclick: () => { this.setOverlayOpt("heat_range", null); this.toggleHeatPanel(true); } }, icon("undo", 13));
            const live = (a, b) => {
                this.overlayLocal = Object.assign({}, this.overlayLocal || {}, { heat_range: [a, b] });
                this.paintPairHeat();
                reset.disabled = false;
            };
            this.heatSlider = new window.PlexoraSlider(null, {
                mode: "range", scale: "linear", min: 0, max, step: decimals ? 0.1 : 1,
                low: Math.min(r.lo, max), high: Math.min(r.hi, max), decimals,
                format: (v) => Number(v).toFixed(decimals), fitFields: { low: 4, high: 5 },
                ariaLabels: ["Color range: clear below", "Color range: deepest from"],
                onInput: ([a, b]) => live(a, b),
                onChange: ([a, b]) => this.setOverlayOpt("heat_range", [a, b]),
            });
            this.heatSlider.el.style.setProperty("--plx-slider-accent", "#f03b20");
            this.heatPanel = h("div.sm-emb-heatpanel.sm-glass.is-active", { role: "dialog", "aria-label": "Density color range" },
                h("div.sm-emb-heatpanel-head", null, h("span", null, this.heatLabel), reset),
                h("div.sm-emb-heatpanel-range", null, this.heatSlider.el),
                h("div.sm-emb-heatpanel-hint", null, "Clear below the first number, deepest red from the second."));
            ["pointerdown", "wheel", "dblclick", "keydown"].forEach((type) => this.heatPanel.addEventListener(type, (e) => e.stopPropagation()));
            const keyBottom = parseFloat(getComputedStyle(this.heatKey).bottom) || 10;
            this.heatPanel.style.bottom = keyBottom + this.heatKey.offsetHeight + 6 + "px";
            this.plot.append(this.heatPanel);
            this.heatKey.classList.add("is-active");
            this.heatOutside = (e) => {
                if (this.heatPanel && !this.heatPanel.contains(e.target) && !this.heatKey.contains(e.target)) this.toggleHeatPanel(false);
            };
            this.heatEscape = (e) => { if (e.key === "Escape") { e.stopPropagation(); this.toggleHeatPanel(false); } };
            document.addEventListener("pointerdown", this.heatOutside, true);
            document.addEventListener("keydown", this.heatEscape, true);
        }

        /** The heat key's words and bar (the hotspot score, or a pair's density, whose range a click adjusts). */
        paintHeatKey(label, lo, hi, gradient, adjustable) {
            const k = this.heatKey;
            k.textContent = "";
            const can = Boolean(adjustable && window.PlexoraSlider);
            k.classList.toggle("is-adjustable", can);
            if (can) {
                k.setAttribute("role", "button");
                k.setAttribute("tabindex", "0");
                k.setAttribute("data-tip", "Adjust the color range");
            } else {
                k.removeAttribute("role");
                k.removeAttribute("tabindex");
                k.removeAttribute("data-tip");
            }
            const bar = h("span.sm-emb-heatkey-bar");
            if (gradient) bar.style.background = gradient;
            k.setAttribute("aria-label", label + ": " + lo + " to " + hi);
            k.append(h("span.sm-emb-heatkey-label", null, label), h("span.sm-emb-heatkey-row", null, h("span", null, lo), bar,
                h("span", null, hi)));
        }

        /** What the pair on screen is, in the result's own terms, under the legend. */
        paintPairNote() {
            if (!this.pairNote) {
                this.pairNote = h("div.sm-emb-pairnote", { hidden: true, role: "note" });
                if (this.legendCol) this.legendCol.append(this.pairNote);
                else if (this.plot) this.plot.append(this.pairNote);
            }
            const node = this.pairNote;
            // Last in the column: under the legend and the scale's own switches.
            if (this.legendCol && node.parentNode === this.legendCol) this.legendCol.append(node);
            node.classList.remove("sm-emb-places");
            if (this.places && this.placesSpec()) { this.places.paintNote(node); return; }
            const p = this.pair;
            node.textContent = "";
            node.hidden = !p;
            if (!p) return;
            const m = p.meta;
            const num = (v) => Number(v || 0).toLocaleString();
            // Three figures are as many as a reader uses.
            const fig = (v) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : String(Number(Number(v).toPrecision(3))));
            const said = this.lengths();
            const len = (v) => fig(v * said.scale) + " " + said.unit;
            const lines = [];
            const a = p.spec.from, b = p.spec.to;
            if (m.tool === "interaction") {
                const graph = m.method === "knn"
                    ? "among each cell's " + num((m.knn || 1) - 1) + " nearest (k = " + num(m.knn) + " with the cell itself)"
                    : m.method === "delaunay" ? "joined by the triangulation" : "within " + len(m.radius || 0);
                lines.push(h("b", null, num(m.observed) + " neighbor pairs " + graph),
                    " in " + (m.image || "this image") + ": the edges the step counted" + (m.directed ? ", from each " + (a || "cell") + " to its neighbors." : "."));
                if (a && b) {
                    lines.push(h("br"), num(m.n_from_with) + " of " + num(m.n_from) + " " + a + " next to " + b);
                    if (a !== b) lines.push("; " + num(m.n_to_with) + " of " + num(m.n_to) + " " + b + " next to " + a);
                    lines.push(". Pale: none near. Gray: other cells.");
                } else {
                    lines.push(h("br"), num(a ? m.n_from_with : m.n_to_with) + " of " + num(a ? m.n_from : m.n_to) + " " + (a || b)
                        + " have a neighbor; their neighbors in their own colors.");
                }
                if (p.spec.density) lines.push(h("br"), "Density counts neighbor pairs per area: it follows how crowded the tissue is.");
            } else if (b) {
                lines.push(h("b", null, (a ? "Each " + a : "Every cell") + " colored by its distance to the nearest " + b),
                    ", as the step stored it" + (m.median !== null && m.median !== undefined ? ": median " + len(m.median) + " in " + m.image : "") + ".");
                if (p.spec.density) lines.push(h("br"), "Density counts the cells within " + this.pairNear() + " " + this.nearUnit()
                    + " of a " + b + ", per area: it follows how crowded the tissue is.");
            } else {
                const shares = (m.shares || []).map((v, k) => [v, k]).filter(([v]) => v).sort((x, y) => y[0] - x[0]).slice(0, 4);
                const total = (m.shares || []).reduce((x, y) => x + y, 0) || 1;
                lines.push(h("b", null, "Each " + a + " colored by the cell type nearest to it"),
                    ": " + shares.map(([v, k]) => (m.categories || [])[k] + " " + Math.round((100 * v) / total) + "%").join(", ") + ". Its own type is left out.");
            }
            lines.forEach((x) => node.append(x));
        }

        // -- Cell polarization (`scatter.polar`, scimapPolar.js) ------------------------------------------------

        polarSpec() { return (this.scatter && this.scatter.polar) || null; }

        /** Which layers the view draws: the arrows, the cells coloured as a heatmap, or both. */
        polarLayers() {
            const l = (this.polarSpec() || {}).layers || "vectors";
            return { vectors: l !== "heat", heat: l !== "vectors" };
        }

        /** Reads one marker of the step on the image shown (`polar.bin`), then paints it. */
        async loadPolar() {
            const spec = this.polarSpec();
            const seq = (this.polarSeq = (this.polarSeq || 0) + 1);
            this.togglePolarPanel(false);
            if (!spec || !spec.marker || !this.state.info || !this.o.cell || !this.gl || !window.ScimapPolar) {
                if (this.polar && this.polar.fields) this.polar.fields.destroy();
                this.polar = null;
                if (this.gl) this.gl.setArrows(null);
                this.paintPolar();
                return;
            }
            try {
                const got = await this.data.polar(this.o.cell, this.state.image || "", spec, this.state.info.stamp);
                if (seq !== this.polarSeq) return;
                const P = window.ScimapPolar;
                const a = got.arrays;
                const placed = P.place(this.gl.xy, a.rows);
                if (got.meta.spacing) placed.spacing = got.meta.spacing;
                if (this.polar && this.polar.fields) this.polar.fields.destroy();
                this.polar = { spec, meta: got.meta, rows: a.rows, pol: a.pol, targets: a.targets, placed,
                               level: null, at: new Map() };
                // Each level's field, binned once; a large slide's on a Worker, the map redrawn when it comes.
                const polar = this.polar;
                polar.fields = P.binner(placed, a.pol, got.meta, () => {
                    if (this.polar === polar && polar.level === "field" && this.gl) this.gl.redraw();
                });
                a.rows.forEach((row, k) => this.polar.at.set(row, k));
                this.gl.setArrowSet("cells", placed.at, a.pol);
                // Point toward Where they touch: each stretch of outline shared with a target (server/polar.arcs).
                this.gl.setArrowSet("contacts", a.arc_at || null, a.arc_pol || null);
            } catch (err) {
                if (seq !== this.polarSeq) return;
                if (this.polar && this.polar.fields) this.polar.fields.destroy();
                this.polar = null;
                this.gl.setArrows(null);
                this.flash(err.message || "The vectors could not be read.");
            }
            this.paintPolar();
        }

        /** The arrows, the colours, the chip, the key and the note, from what was read and the view's settings. */
        paintPolar() {
            const p = this.polar;
            const spec = this.polarSpec();
            if (p && spec) p.spec = spec;
            if (this.gl) {
                const P = window.ScimapPolar;
                const contacts = this.polarContacts();
                this.gl.setContacts(contacts ? { lut: P.lut("contact"), none: P.NO_TARGET_RGB, length: p.meta.arc_max || 1,
                                                 casing: this.tissue ? [255, 255, 255, 0.82] : [20, 23, 33, 0.78] } : null);
                if (p && this.polarLayers().vectors) {
                    const color = p.spec.color === "toward" && p.meta.tested ? "toward" : "strength";
                    // With the Contacts layer on, the arrows are white: the colour is the bars'.
                    this.gl.setArrows({ color, lut: P.lut(color), none: P.NO_TARGET_RGB, solid: contacts ? [255, 255, 255] : null,
                                        scale: this.polarNum("scale", 1),
                                        opacity: this.polarNum("opacity", 0.9), min: this.polarNum("min", 0),
                                        casing: this.tissue ? [255, 255, 255, 0.82] : [20, 23, 33, 0.78],
                                        plan: (u) => this.polarPlan(u) });
                } else {
                    this.gl.setArrows(null);
                }
            }
            this.paintPairChip();
            this.paintColors();
            this.followAsked();
            this.paintPairImage();
            this.placeDots();
            this.paintPolarKey();
            this.paintPolarNote();
            this.paintLegend();
        }

        /** Point toward Where they touch, with the Contacts layer on and stretches to draw. */
        polarContacts() {
            const p = this.polar;
            return Boolean(p && p.spec && p.spec.contacts && p.meta.tested && p.meta.direction === "contact" && p.meta.n_arcs);
        }

        /** "toward the neighbors carrying X" (or "the touching cells carrying X"): what the cosine is measured to. */
        polarToward(name) {
            const p = this.polar;
            const touch = p && p.meta.direction === "contact";
            return "toward the " + (touch ? "touching cells" : "neighbors") + " carrying " + (name || (p && p.meta.to) || "the other");
        }

        /** A slider's value: set on the page (`polarLocal`), else the view's. */
        polarNum(key, fallback) {
            const local = (this.polarLocal || {})[key];
            const v = local !== undefined ? local : (this.polarSpec() || {})[key];
            return typeof v === "number" && v === v ? v : fallback;
        }

        /** A slider moved: a uniform, nothing re-read. `keep`: kept on the view (`o.onOverlay`, LOCAL). */
        setPolarOpt(key, value, keep) {
            const name = { polar_scale: "scale", polar_opacity: "opacity", polar_min: "min" }[key] || key;
            this.polarLocal = Object.assign({}, this.polarLocal || {}, { [name]: value });
            if (this.gl) this.gl.setArrowStyle({ [name]: value });
            if (this.polarLayers().heat) this.polarColorsSoon();
            this.paintPolarKey();
            if (keep && this.o.onOverlay) this.o.onOverlay(key, value);
        }

        /** Heatmap colours follow the opacity and minimum strength; one repaint a frame while a slider moves. */
        polarColorsSoon() {
            if (this.polarFrame) return;
            this.polarFrame = requestAnimationFrame(() => { this.polarFrame = 0; this.paintColors(); });
        }

        /** At a camera (`u`: data units per CSS pixel): one arrow per cell, or the mean field of the level's
         *  squares, binned once per level and kept. Runs inside each draw, so it never waits on a bin: while a
         *  large slide's level is binned on the Worker, the nearest level binned stands in (none yet: no arrows)
         *  and the map is redrawn when it comes. */
        polarPlan(u) {
            const p = this.polar;
            if (!p) return null;
            const P = window.ScimapPolar;
            const e = p.placed.extent;
            const w = (this.canvas.clientWidth || 1) * u, hgt = (this.canvas.clientHeight || 1) * u;
            const area = Math.max((e[1] - e[0]) * (e[3] - e[2]), 1e-9);
            const view = Math.min(1, (w * hgt) / area);
            const level = P.level(p.placed, u, view, p.level);
            if (level === "cells") {
                p.level = "cells";
                p.binned = null;
                return { set: "cells", lengthPerUnit: P.lengthScale(p.meta, p.placed.spacing) };
            }
            const zoom = (this.gl.view && this.gl.view.zoom) || 1;
            const size = P.binSize(e, zoom);
            const field = p.fields.get(size.octave, size.size) || p.fields.nearest(size.octave);
            if (!field) {
                p.level = "field";
                p.binned = null;
                return null;
            }
            // A level's square side names it (the key says which is shown).
            if (p.fieldShown !== field.size) {
                this.gl.setArrowSet("field", field.at, field.pol);
                p.fieldShown = field.size;
            }
            p.level = "field";
            p.binned = field;
            return { set: "field", lengthPerUnit: P.lengthScale(p.meta, field.size) };
        }

        /** After a draw: the key says which level is shown, when it changed. */
        polarViewChanged() {
            const p = this.polar;
            if (!p) return;
            const shown = p.level === "field" ? "field:" + p.fieldShown : p.level;
            if (shown !== this.polarShown) {
                this.polarShown = shown;
                this.paintPolarKey();
            }
        }

        /** Each cell's colour: with the heatmap layer, a cell with a vector by its strength or toward its target,
         *  the targets in their colour at half strength, the rest faint; arrows alone, every cell faint and the
         *  targets at half strength, so the arrows read. Also the mask's colours (`pairMask`). */
        polarColors(n, alpha) {
            const p = this.polar;
            if (!p) return null;
            const P = window.ScimapPolar;
            const heat = this.polarLayers().heat;
            const color = p.spec.color === "toward" && p.meta.tested ? "toward" : "strength";
            const lut = P.lut(color);
            const rgba = new Uint8Array(n * 4);
            const mask = new Uint8Array(n * 4);
            const faint = this.tissue || this.glass ? [150, 158, 172] : [211, 217, 226];
            const faintAlpha = Math.round(alpha * (heat ? 0.4 : 0.55));
            for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                rgba[o] = faint[0]; rgba[o + 1] = faint[1]; rgba[o + 2] = faint[2]; rgba[o + 3] = faintAlpha;
            }
            const cats = p.meta.categories || [];
            const own = (p.meta.colors || []).map(hex);
            const meta = this.colorMeta;
            const codes = meta && meta.kind === "category" && meta.column === p.meta.column ? this.colorValues : null;
            const toAlpha = Math.round(alpha * 0.5);
            const targets = p.targets || [];
            for (let k = 0; k < targets.length; k += 1) {
                const i = targets[k];
                const c = (codes && own[codes[i]]) || (p.spec.to ? own[cats.indexOf(p.spec.to)] : null) || [43, 50, 75];
                const o = i * 4;
                rgba[o] = c[0]; rgba[o + 1] = c[1]; rgba[o + 2] = c[2]; rgba[o + 3] = toAlpha;
                mask[o] = c[0]; mask[o + 1] = c[1]; mask[o + 2] = c[2]; mask[o + 3] = toAlpha;
            }
            if (heat) {
                const min = Math.round(this.polarNum("min", 0) * 255);
                const a = Math.round(alpha * this.polarNum("opacity", 0.9));
                const pol = p.pol;
                for (let k = 0; k < p.rows.length; k += 1) {
                    if (pol[k * 4 + 2] < min) continue;
                    const i = p.rows[k];
                    const o = i * 4;
                    let c;
                    if (color === "toward") {
                        const t = pol[k * 4 + 3];
                        c = t === P.NO_TARGET ? P.NO_TARGET_RGB : null;
                        if (!c) { const j = Math.round((t * 255) / 254) * 4; c = [lut[j], lut[j + 1], lut[j + 2]]; }
                    } else {
                        const j = pol[k * 4 + 2] * 4;
                        c = [lut[j], lut[j + 1], lut[j + 2]];
                    }
                    rgba[o] = c[0]; rgba[o + 1] = c[1]; rgba[o + 2] = c[2]; rgba[o + 3] = a;
                    mask[o] = c[0]; mask[o + 1] = c[1]; mask[o + 2] = c[2]; mask[o + 3] = a;
                }
            }
            this.pairMask = mask;
            return rgba;
        }

        /** The marker and the pair, named on the plot bar in place of Color by: the marker opens its list
         *  (`onPolarPick`), each side its list of cell types (`onPairPick`). Before cell types, the marker alone. */
        paintPolarChip() {
            const chip = this.pairChip;
            const spec = this.polarSpec();
            chip.hidden = false;
            if (this.colorLabel) this.colorLabel.hidden = true;
            if (this.colorSelect) this.colorSelect.hidden = true;
            chip.textContent = "";
            this.paintPolarOpts();
            const m = (this.polar && this.polar.meta) || {};
            const cats = (m.categories || []).map(String);
            const colors = m.colors || [];
            const markerPick = this.o.onPolarPick;
            const marker = markerPick
                ? h("button.sm-emb-pairchip-side.sm-emb-polarchip-marker", { type: "button", "aria-haspopup": "dialog",
                    "aria-label": "Marker: " + spec.marker + ". Change", "data-polar-marker": "1", "data-tip": "Change the marker",
                    onclick: (e) => markerPick(e.currentTarget) }, h("span.sm-emb-pairchip-name", null, spec.marker), icon("chevD", 12))
                : h("span.sm-emb-pairchip-side", null, h("span.sm-emb-pairchip-name", null, spec.marker));
            chip.append(marker);
            this.paintPolarSentence(spec, cats);
            if (!spec.tested) return;
            const pick = this.o.onPairPick;
            // A cell type wears its notebook colour; a marker, or all cells, no dot. The cells read open their
            // list only when the step was split by cell type.
            const side = (key, name, every) => {
                const k = name ? cats.indexOf(String(name)) : -1;
                const dot = k >= 0 ? h("span.sm-emb-pairchip-dot") : null;
                if (dot && colors[k]) dot.style.background = colors[k];
                const label = (key === "from" ? "Cells: " : "Toward: ") + (name || every);
                return pick && (key !== "from" || spec.groups)
                    ? h("button.sm-emb-pairchip-side", { type: "button", "aria-haspopup": "dialog", "aria-label": label + ". Change",
                        "data-pair-side": key, "data-tip": key === "from" ? "Change the cells that point" : "Change what they point toward",
                        onclick: (e) => pick(key, e.currentTarget) },
                        dot, h("span.sm-emb-pairchip-name", null, name || every), icon("chevD", 12))
                    : h("span.sm-emb-pairchip-side", { "aria-label": label }, dot, h("span.sm-emb-pairchip-name", null, name || every));
            };
            chip.append(h("span.sm-emb-pairchip-dotsep", { "aria-hidden": "true" }, "·"),
                side("from", spec.from, "All cells"), h("span.sm-emb-pairchip-arrow", { "aria-hidden": "true" }, "→"),
                side("to", spec.to, "—"));
        }

        /** Cell polarization's map has no "How to select": hidden there, the sentence alone on its row (owner
         *  2026-12-16; its Customize is left off by the page, scimapViews.js); every other map keeps it. */
        polarBarIcons(polar) {
            if (this.helpButton) this.helpButton.hidden = polar;
        }

        /** The chip as a statement of what the map shows (owner 2026-12-16: "The image shows …", not a question):
         *  "The map shows where CD11C sits inside each cell, colored by whether it points toward (red) or away from
         *  (blue) the MHCII-positive cells it touches." With Strength, what the colour is instead; cells read, when
         *  not all, named; a cell type as the target said as one; before the test, the marker alone. */
        paintPolarSentence(spec, cats) {
            const node = this.pairSentence;
            if (!node) return;
            node.hidden = !spec || !spec.marker;
            if (this.pairBreak) this.pairBreak.hidden = node.hidden;
            this.polarBarIcons(!node.hidden);
            if (node.hidden) return;
            const where = spec.tested && spec.from ? "inside each of the " + spec.from : "inside each cell";
            let said = "The map shows where " + spec.marker + " sits " + where;
            if (spec.tested && spec.to) {
                const type = cats.indexOf(String(spec.to)) >= 0;
                const touch = spec.direction === "contact";
                const target = type ? (touch ? "the " + spec.to + " it touches" : "its neighboring " + spec.to)
                    : (touch ? "the " + spec.to + "-positive cells it touches" : "its " + spec.to + "-positive neighbors");
                said += spec.color === "toward"
                    ? ", colored by whether it points toward (red) or away from (blue) " + target
                    : ", colored by how strongly it gathers to one side; Toward colors it by whether it points at " + target;
            }
            node.textContent = said + ".";
            // The rule a reader would not guess, on hover: a neighbor carrying the marker never counts.
            node.title = spec.tested && spec.to ? "A neighbor carrying " + spec.marker + " itself is never counted: its "
                + spec.marker + " spills into the cell." : "";
        }

        /** Vectors | Heatmap | Both, and what colours them: Toward the target or Strength. */
        paintPolarOpts() {
            const box = this.pairOpts;
            box.textContent = "";
            const spec = this.polarSpec();
            const set = this.o.onPairOpt;
            box.hidden = !(spec && set && window.ScimapUi && window.ScimapUi.segmented);
            if (box.hidden) return;
            const layers = window.ScimapUi.segmented({ label: "What is drawn", value: spec.layers || "vectors",
                choices: [{ value: "vectors", label: "Vectors", tip: "An arrow from each cell, where its marker gathers" },
                          { value: "heat", label: "Heatmap", tip: "Each cell colored, no arrows" },
                          { value: "both", label: "Both", tip: "Arrows over the colored cells" }],
                onChange: (v) => set("polar_layers", v) });
            box.append(layers.node);
            if (spec.tested) {
                const touch = spec.direction === "contact";
                const on = Boolean(spec.contacts && touch);
                const off = on ? "The Contacts layer colors the borders; the arrows are white" : null;
                const color = window.ScimapUi.segmented({ label: "Color by", value: spec.color || "toward",
                    choices: [{ value: "toward", label: "Toward", disabled: off,
                                tip: "Red toward the " + (touch ? "touching cells" : "neighbors") + " carrying the Toward choice, blue away, gray where the cell was not scored" },
                              { value: "strength", label: "Strength", disabled: off, tip: "How strongly the marker is gathered to one side" }],
                    onChange: (v) => set("polar_color", v) });
                box.append(color.node);
                if (touch) {
                    const sw = window.ScimapUi.toggle({ on, label: "Contacts", onChange: (v) => set("polar_contacts", v) });
                    box.append(h("label.sm-emb-pairopt", { "data-tip": "Each stretch of outline a cell shares with a target, colored by the marker there" },
                        sw.node, h("span", null, "Contacts")));
                }
            }
        }

        /** The glass key: the colour ramp, the arrows' level ("One arrow per cell" or the square's size), and a
         *  click for the sliders. */
        paintPolarKey() {
            const k = this.polarKey;
            if (!k) return;
            const p = this.polar;
            k.hidden = !p;
            if (!p) return;
            const P = window.ScimapPolar;
            const contacts = this.polarContacts();
            const color = contacts ? "contact" : p.spec.color === "toward" && p.meta.tested ? "toward" : "strength";
            k.textContent = "";
            const bar = h("span.sm-emb-heatkey-bar");
            bar.style.background = P.gradient(color);
            const toward = this.polarToward(p.meta.to || p.spec.to);
            const label = color === "contact" ? p.meta.marker + " at the border with " + (p.meta.to || p.spec.to || "the carriers")
                : color === "toward" ? toward.charAt(0).toUpperCase() + toward.slice(1) : p.meta.marker + " strength";
            const ends = color === "contact" ? ["dimmer", "brighter"] : color === "toward" ? ["away", "toward"] : ["weak", "strong"];
            const fig = (v) => String(Number(Number(v).toPrecision(2)));
            let level = "";
            if (this.polarLayers().vectors) {
                if (p.level === "field" && p.binned) {
                    level = "Mean per " + fig(p.binned.size * this.lengths().scale) + " " + this.lengths().unit + " square";
                } else {
                    level = "One per cell";
                }
            }
            const min = this.polarNum("min", 0);
            // The grey swatch sits on the ramp's row: one word, the full meaning in the key's label for readers.
            const none = color === "toward" ? "not scored: no carrier to one side"
                : color === "contact" ? "not measured there" : "";
            const ramp = h("span.sm-emb-heatkey-row", null, h("span", null, ends[0]), bar, h("span", null, ends[1]));
            if (none) ramp.append(h("span.sm-emb-polarkey-none", { title: none }, h("span.sm-emb-polarkey-swatch"), "none"));
            const rows = [h("span.sm-emb-heatkey-label", null, label), ramp];
            const m = p.meta;
            // A pair with no scored cell draws what any other would: say so on the map (owner 2026-12-16,
            // "changing the pair does not change the plot").
            if (m.tested && !Number(m.n_in_reach)) {
                rows.unshift(h("span.sm-emb-polarkey-empty", { title: this.polarNoneWhy() },
                    "Nothing scored toward " + (m.to || p.spec.to || "them")));
            }
            if (color === "strength" && m.tested) rows.push(h("span.sm-emb-polarkey-level", null, "The same for any Toward choice"));
            if (contacts) level = level ? level + "; arrows white" : "";
            if (level) rows.push(h("span.sm-emb-polarkey-level", null, level));
            if (min > 0) rows.push(h("span.sm-emb-polarkey-level", null, "Strength ≥ " + fig(min * (p.meta.strength_max || 1))));
            k.setAttribute("aria-label", label + ". " + (none ? "Gray: " + none + ". " : "") + level + ". Adjust the arrows");
            k.append(...rows);
        }

        /** Over the key, glass: Vector scale, Opacity and Minimum strength. Each a uniform: dragging uploads
         *  nothing. Open until a press outside or Escape. */
        togglePolarPanel(force) {
            const open = force === undefined ? !this.polarPanel : force;
            if (!open || !this.polar || !window.PlexoraSlider) {
                (this.polarSliders || []).forEach((sl) => { if (sl && sl.destroy) sl.destroy(); });
                if (this.polarPanel) this.polarPanel.remove();
                this.polarPanel = null;
                this.polarSliders = [];
                if (this.polarKey) this.polarKey.classList.remove("is-active");
                document.removeEventListener("pointerdown", this.polarOutside, true);
                document.removeEventListener("keydown", this.polarEscape, true);
                return;
            }
            if (this.polarPanel) this.togglePolarPanel(false);
            const smax = this.polar.meta.strength_max || 1;
            const one = (key, label, min, max, step, value, decimals, show) => {
                const slider = new window.PlexoraSlider(null, { mode: "single", min, max, step, value, decimals,
                    ariaLabel: label, format: show,
                    onInput: (v) => this.setPolarOpt(key, v, false),
                    onChange: (v) => this.setPolarOpt(key, v, true) });
                this.polarSliders.push(slider);
                return h("div.sm-emb-polarpanel-row", null, h("span.sm-emb-polarpanel-label", null, label), slider.el);
            };
            this.polarSliders = [];
            const rows = [one("polar_scale", "Length", 0.25, 4, 0.05, this.polarNum("scale", 1), 2),
                          one("polar_opacity", "Opacity", 0.1, 1, 0.05, this.polarNum("opacity", 0.9), 2),
                          one("polar_min", "Min. strength", 0, 1, 0.01, this.polarNum("min", 0), 2,
                              (v) => String(Number((Number(v) * smax).toPrecision(2))))];
            // What the length means sits on the title's tip, not under the sliders.
            this.polarPanel = h("div.sm-emb-heatpanel.sm-emb-polarpanel.sm-glass.is-active", { role: "dialog", "aria-label": "Arrows" },
                h("div.sm-emb-heatpanel-head", { "data-tip": "Length: each cell's vector after the image's shared direction is removed. Zoomed out, an arrow is the mean of a square." },
                    h("span", null, "Arrows")), ...rows);
            ["pointerdown", "wheel", "dblclick", "keydown"].forEach((type) => this.polarPanel.addEventListener(type, (e) => e.stopPropagation()));
            const keyBottom = parseFloat(getComputedStyle(this.polarKey).bottom) || 10;
            this.polarPanel.style.bottom = keyBottom + this.polarKey.offsetHeight + 6 + "px";
            this.plot.append(this.polarPanel);
            this.polarKey.classList.add("is-active");
            this.polarOutside = (e) => {
                if (this.polarPanel && !this.polarPanel.contains(e.target) && !this.polarKey.contains(e.target)) this.togglePolarPanel(false);
            };
            this.polarEscape = (e) => { if (e.key === "Escape") { e.stopPropagation(); this.togglePolarPanel(false); } };
            document.addEventListener("pointerdown", this.polarOutside, true);
            document.addEventListener("keydown", this.polarEscape, true);
        }

        /** What the arrows are, in the result's own terms, under the legend. */
        /** Why a pair scored no cell: no neighbor of the Toward choice that does not carry the marker itself. */
        polarNoneWhy() {
            const m = (this.polar && this.polar.meta) || {};
            const touch = m.direction === "contact";
            const to = m.to || "cells of the other";
            return "None is scored: no " + to + " without " + m.marker + " of their own " + (touch ? "touch" : "sit beside")
                + " these cells. A " + (touch ? "touching cell" : "neighbor") + " carrying " + m.marker + " is never counted (its "
                + m.marker + " spills into the cell); choose another Toward.";
        }

        paintPolarNote() {
            if (!this.pairNote) {
                this.pairNote = h("div.sm-emb-pairnote", { hidden: true, role: "note" });
                if (this.legendCol) this.legendCol.append(this.pairNote);
                else if (this.plot) this.plot.append(this.pairNote);
            }
            const node = this.pairNote;
            if (this.legendCol && node.parentNode === this.legendCol) this.legendCol.append(node);
            const p = this.polar;
            if (!p) { if (!this.pair) { node.textContent = ""; node.hidden = true; } return; }
            node.textContent = "";
            node.hidden = false;
            const m = p.meta;
            const num = (v) => Number(v || 0).toLocaleString();
            const fig = (v) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : String(Number(Number(v).toPrecision(3))));
            const lines = [h("b", null, num(m.n_sources) + " " + (m.from ? "cells of " + m.from : "cells") + " carry "
                + (/^[aeiou]/i.test(m.marker || "") ? "an " : "a ") + m.marker + " vector"), " in " + (m.image || "this image") + " (of " + num(m.n_cells) + " cells)."];
            if (m.tested && !Number(m.n_in_reach)) {
                lines.push(h("br"), this.polarNoneWhy());
            } else if (m.tested) {
                const near = m.direction === "contact" ? "touching cells" : "neighbors";
                lines.push(h("br"), num(m.n_in_reach) + " have " + near + " carrying " + (m.to || "the other")
                    + " to one side and are scored; " + num(m.n_toward) + " point toward them"
                    + (m.mean_score != null ? " (mean score " + (m.mean_score >= 0 ? "+" : "") + fig(m.mean_score) + ")" : "") + ".");
                const contacts = this.polarContacts();
                if (contacts) {
                    lines.push(h("br"), "The arrows are white so the borders read.");
                } else if (p.spec && p.spec.color === "toward") {
                    lines.push(h("br"), "Color is how squarely each scored cell faces those " + near + ", −1 away to +1 toward. The mean score averages that times the cell's strength.");
                } else {
                    lines.push(h("br"), "Color is how strongly each cell gathers " + m.marker + " to one side, weak to strong, whichever way it points."
                        + " The mean score averages this strength times how squarely each scored cell faces those " + near + " (Color: Toward).");
                }
                if (contacts) {
                    lines.push(h("br"), num(m.n_arcs) + " stretches of shared border, each colored by " + m.marker
                        + " there against the rest of its cell's outline (log2, ±" + (m.arc_span || 1) + " at the ends)"
                        + (m.n_arcs_measured < m.n_arcs ? "; " + num(m.n_arcs - m.n_arcs_measured) + " not measured" : "") + ".");
                }
            } else {
                lines.push(h("br"), "Measured only: run the step again to test which markers point toward which neighbors.");
            }
            lines.forEach((x) => node.append(x));
        }

        /** The view's box in data units, a little larger than the screen. */
        viewBox() {
            const w = this.canvas.clientWidth || 1, hh = this.canvas.clientHeight || 1;
            const [x0, y0] = this.gl.toData(0, 0);
            const [x1, y1] = this.gl.toData(w, hh);
            const px = Math.abs(x1 - x0) * 0.25, py = Math.abs(y1 - y0) * 0.25;
            return [Math.min(x0, x1) - px, Math.min(y0, y1) - py, Math.max(x0, x1) + px, Math.max(y0, y1) + py];
        }

        /** More lines than one answer carries: once the view has settled, the lines touching it. */
        pairViewChanged() {
            const l = this.links;
            if (!l || !l.cut || !this.pair) return;
            clearTimeout(this.boxTimer);
            this.boxTimer = setTimeout(async () => {
                const want = this.viewBox();
                const have = l.box;
                if (have && want[0] >= have[0] && want[1] >= have[1] && want[2] <= have[2] && want[3] <= have[3]) return;
                const seq = this.pairSeq;
                try {
                    const got = await this.data.pair(this.o.cell, this.state.image || "", this.pair.spec, want, this.state.info.stamp);
                    if (seq !== this.pairSeq || !this.links) return;
                    this.links = { pairs: got.arrays.pairs, cut: true, total: this.links.total, box: got.meta.cut ? null : want,
                                   boxCut: Boolean(got.meta.cut) };
                    this.paintOverlay();
                } catch (err) { /* the lines already held stay */ }
            }, 300);
        }

        /** The pair's lines, once they can be told apart: at most LINKS_MOST on screen and at least LINKS_SHORTEST
         *  long; until then a note says how many there are. Over an image light, on the map dark. */
        /** The links' two ends in data units (x0, y0, x1, y1 each), and their mean and median length: read once per
         *  set of links, so a frame only moves them to the screen. */
        linkSegments() {
            const links = this.links;
            const xy = this.gl.xy;
            if (links.segments && links.segments.xy === xy) return links.segments;
            const pairs = links.pairs;
            const n = pairs.length >> 1;
            const ends = new Float32Array(4 * n);
            const lengths = new Float32Array(n);
            let sum = 0;
            for (let k = 0; k < n; k += 1) {
                const i = pairs[2 * k], j = pairs[2 * k + 1];
                const x0 = xy[2 * i], y0 = xy[2 * i + 1], x1 = xy[2 * j], y1 = xy[2 * j + 1];
                ends[4 * k] = x0; ends[4 * k + 1] = y0; ends[4 * k + 2] = x1; ends[4 * k + 3] = y1;
                lengths[k] = Math.hypot(x1 - x0, y1 - y0);
                sum += lengths[k];
            }
            const sorted = lengths.slice().sort();
            links.segments = { xy, ends, n, mean: n ? sum / n : 0, median: n ? sorted[n >> 1] : 0,
                               screen: new Float32Array(4 * Math.min(n, LINKS_MOST)) };
            return links.segments;
        }

        /** The links as they would be drawn now: in view, on screen (`out`, `m` numbers), and whether they wait for
         *  a zoom (`wait`). Shared by the map and its figure download. */
        linkFrame(w, hgt) {
            const links = this.links;
            const seg = this.linkSegments();
            // The camera once per frame (scimapScatterGL `toScreen`, inlined): 9,206 links took 21 ms a frame when
            // each end asked the canvas its size again.
            const gl = this.gl;
            const inv = 1 / gl.unitsPerPixel();
            const cx = gl.view.cx, cy = gl.view.cy, ys = gl.ySign, hw = w / 2, hh = hgt / 2;
            const ends = seg.ends, out = seg.screen;
            let inView = 0, m = 0;
            for (let k = 0, o = 0; k < seg.n; k += 1, o += 4) {
                const ax = (ends[o] - cx) * inv + hw, ay = (cy - ends[o + 1]) * ys * inv + hh;
                const bx = (ends[o + 2] - cx) * inv + hw, by = (cy - ends[o + 3]) * ys * inv + hh;
                if ((ax < 0 && bx < 0) || (ax > w && bx > w) || (ay < 0 && by < 0) || (ay > hgt && by > hgt)) continue;
                inView += 1;
                if (inView <= LINKS_MOST) { out[m] = ax; out[m + 1] = ay; out[m + 2] = bx; out[m + 3] = by; m += 4; }
            }
            const median = seg.median * inv;
            const mean = seg.mean * inv;
            // How much of the plot the lines would cover: past LINKS_INK they are a mesh that hides the cells
            // and the image (9,206 links at 30 µm over a whole Orion region), so they wait for a zoom.
            const ink = (mean * Math.min(inView, LINKS_MOST)) / Math.max(1, w * hgt);
            const partial = links.cut && !links.box;
            const wait = inView > LINKS_MOST || median < LINKS_SHORTEST || ink > LINKS_INK || partial;
            // Fainter as they crowd, so the cells under them still read.
            const fade = Math.max(0.3, Math.min(1, LINKS_INK_FULL / Math.max(ink, 1e-6)));
            const onDark = Boolean(this.tissue || this.glass);
            return { inView, m, out, wait, partial, color: onDark ? [255, 255, 255] : [43, 50, 75],
                     alpha: (onDark ? 0.72 : 0.55) * fade };
        }

        paintLinks(g, w, hgt) {
            if (!this.links || !this.gl) return;
            const f = this.linkFrame(w, hgt);
            if (f.wait) {
                if (f.inView) this.paintPill(g, w, "Zoom in to see the " + (f.partial ? "" : f.inView.toLocaleString() + " ") + "links");
                return;
            }
            const out = f.out;
            g.save();
            g.lineWidth = 1;
            g.strokeStyle = "rgba(" + f.color.join(",") + "," + f.alpha.toFixed(3) + ")";
            g.beginPath();
            for (let k = 0; k < f.m; k += 4) {
                g.moveTo(out[k], out[k + 1]);
                g.lineTo(out[k + 2], out[k + 3]);
            }
            g.stroke();
            g.restore();
        }

        /** A short note at the top of the plot, glass. */
        paintPill(g, w, text) {
            g.save();
            g.font = "500 12px " + (getComputedStyle(this.root).fontFamily || "sans-serif");
            const tw = g.measureText(text).width;
            const pw = tw + 24, ph = 26;
            let x = (w - pw) / 2, y = 12;
            // Clear of the controls at the top: the channels at the left, the zoom at the right; under them when
            // the plot is too narrow for all three on one line.
            const plot = this.plot && this.plot.getBoundingClientRect();
            const box = (node) => (node && !node.hidden && node.offsetWidth ? node.getBoundingClientRect() : null);
            const chan = plot && box(this.chanUi && this.chanUi.root);
            const zoom = plot && box(this.zoom);
            const leftEdge = chan ? chan.right - plot.left + 8 : 8;
            const rightEdge = zoom ? zoom.left - plot.left - 8 : w - 8;
            if (x < leftEdge) x = leftEdge;
            if (x + pw > rightEdge) {
                x = Math.max(8, (w - pw) / 2);
                y = (chan ? chan.bottom - plot.top : 12) + 8;
            }
            g.fillStyle = "rgba(18,22,30,0.72)";
            g.strokeStyle = "rgba(255,255,255,0.18)";
            g.beginPath();
            if (g.roundRect) g.roundRect(x, y, pw, ph, 10); else g.rect(x, y, pw, ph);
            g.fill();
            g.stroke();
            g.fillStyle = "rgba(255,255,255,0.94)";
            g.textBaseline = "middle";
            g.fillText(text, x + 12, y + ph / 2);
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
                    this.gl.onView = () => { this.paintHeat(); this.paintOverlay(); this.paintRois(); this.placeCard(); this.pairViewChanged(); this.polarViewChanged(); };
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
                this.loadPair();
                this.loadPolar();
                this.loadPlaces();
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
            // What the page around the map offers as colours of its own (View data > Abundance: the populations
            // in its plots), first in the list. `extraColors: {title, items() -> [{value, label}], owns(value),
            // read(value) -> {meta, arrays: {values}}, recolor(value, code, hex)}`; a value carries a colon, as a
            // stored result's does.
            const extra = this.o.extraColors;
            const mine = extra ? extra.items() : [];
            if (mine.length) groups.unshift({ title: extra.title, items: mine.map((it) => ({ value: it.value, label: it.label })) });
            // The view's own color, when it is not a column as it stands (Distance gradients: a marker in one kind
            // of cell), named as the view says it.
            const own = ownColor(this.scatter);
            if (own) groups.unshift({ title: "This step", items: [{ value: own.value, label: own.label }] });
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
            // How the cells show over the image (Dots, Outlines, Filled; image and cells) is the person's, set on
            // the bottom bar: kept across another colour or image unless the new spec states its own (a notebook
            // view's always does, from its saved options). A colour range belongs to the data it was set on.
            const was = this.overlayLocal || {}, said = spec.overlay || spec.overlay_off || {};
            const kept = {};
            ["mask", "show"].forEach((k) => { if (was[k] !== undefined && said[k] === undefined) kept[k] = was[k]; });
            this.overlayLocal = Object.keys(kept).length ? kept : null;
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
                    if (spec.color_title && this.state.info) this.paintSelects();
                    else this.colorPicker.setValue(spec.color);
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
            if (moved && !recolor && this.o.countImage) this.paintLegend(); // it counts the image on screen
            if (Boolean(spec.in_px) !== Boolean(before.in_px)) {
                // Distances in: the same map, its numbers in the other unit.
                this.paintLegend();
                this.paintPairNote();
                if (this.pairHeat) this.loadPairDensity();
                this.paintPolarKey();
            }
            if (!recolor && JSON.stringify(spec.shown || null) !== JSON.stringify(before.shown || null)) { this.paintColors(); this.paintLegend(); }
            if (Number(spec.points || 1) !== Number(before.points || 1)) this.gl.setStyle({ scale: this.pointScale() });
            this.paintAll();
            if (moved || ((spec.heat || {}).column || null) !== ((before.heat || {}).column || null)) this.loadHeat();
            if (moved || Boolean(spec.overlay) !== Boolean(before.overlay)) {
                this.syncImage();
            } else if (this.tissue && JSON.stringify(spec.overlay) !== JSON.stringify(before.overlay)) {
                if (((spec.overlay || {}).focus || null) !== ((before.overlay || {}).focus || null)) this.paintColors();
                this.followAsked();
                this.paintCellsOnImage();
            }
            if (moved || JSON.stringify(spec.pair || null) !== JSON.stringify(before.pair || null)) this.loadPair();
            else if (this.pair && rescale) this.paintColors();
            const pa = spec.polar || null, pb = before.polar || null;
            const polarKey = (q) => (q ? [q.marker, q.from || "", q.to || ""].join("|") : "");
            if (moved || polarKey(pa) !== polarKey(pb)) this.loadPolar();
            else if (JSON.stringify(pa) !== JSON.stringify(pb)) this.paintPolar();
            const placed = spec.places || null, was0 = before.places || null;
            if (moved || (placed && placed.key) !== (was0 && was0.key)) this.loadPlaces();
            else if (JSON.stringify(placed) !== JSON.stringify(was0)) this.paintPlaces();
        }

        // -- where two types meet (`scatter.places`, scimapPlaces.js) -------------------------------------------

        placesSpec() { return (this.scatter && this.scatter.places) || null; }

        loadPlaces() {
            if (!this.placesSpec() || !window.ScimapPlaces) {
                if (this.places) { this.places.clear(); this.paintPlaces(); this.places = null; }
                return;
            }
            if (!this.places) this.places = new window.ScimapPlaces.Layer(this);
            this.places.load();
        }

        /** The bar, the cells, the legend, the numbers, the squares and their key, from what was read. */
        paintPlaces() {
            this.paintPairChip();
            this.paintColors();
            this.paintLegend();
            this.paintPairNote();
            this.places.paintKey();
            this.paintImageField();
            this.paintHeat();
            this.paintOverlay();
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
            if (this.places && this.gl && !this.state.loading) this.places.fill(g);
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

        /** The page's own colours changed (`extraColors`): list them again, and draw the one shown again. */
        async refreshColors() {
            if (!this.gl || !this.state.info) return;
            this.paintSelects();
            const extra = this.o.extraColors;
            if (extra && extra.owns(this.state.column)) { await this.applyColor(); this.paintAll(); }
        }

        /** What a colour is read as: the column, and the layer when it is the spec's own column; a gene picked on
         *  the map is read from the normalized layer while X holds counts (`gene_layer`), as the download is; pl.pca
         *  colors by X. */
        colorLayer(column) {
            const spec = this.scatter || {}, info = this.state.info || {};
            if (column && column === spec.color) return this.state.layer;
            if (!info.gene_layer || String(this.state.key || "").startsWith("X_pca")) return null;
            return ((info.columns && info.columns.markers) || []).includes(column) ? info.gene_layer : null;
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
                const extra = this.o.extraColors;
                const got = extra && extra.owns(column) ? await extra.read(column)
                    : await this.data.color(column, this.state.info.stamp, this.colorLayer(column));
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

        /** The groups that start off over the image are back on the plain map, and off again over the image. */
        followQuiet() {
            const over = this.showsImage();
            if (over === this.quietOver) return;
            this.quietOver = over;
            if (this.gl && ((this.colorMeta || {}).quiet || []).length) { this.paintColors(); this.paintLegend(); }
        }

        hiddenSet() {
            const column = this.state.column || "", meta = this.colorMeta;
            // Over the image, the groups the map is not about (outside the zone, in no patch) start off: they are most
            // of the cells, and their outlines covered the tissue. A click in the legend brings them back.
            const quiet = this.showsImage() && meta && meta.column === column && meta.quiet || [];
            // The groups chosen on the plot (`shown`): the rest start off, and the legend turns them on as ever.
            const shown = meta && meta.column === column && meta.categories && this.scatter && this.scatter.color === column && this.scatter.shown || null;
            const key = column + (quiet.length ? "|image" : "") + (shown ? "|" + shown.join("|") : "");
            if (!this.hidden.has(key)) {
                this.hidden.set(key, new Set(shown ? meta.categories.map((g, i) => (shown.includes(g) ? -1 : i)).filter((i) => i >= 0)
                    : quiet.map((g) => meta.categories.indexOf(g)).filter((c) => c >= 0)));
            }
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
            const polarRgba = this.polar ? this.polarColors(n, alpha) : null;
            if (polarRgba) {
                // Heatmap: the measured cells larger than the rest, as a pair's are; arrows alone need no larger dots.
                const measured = Math.max(Math.round(alpha * this.polarNum("opacity", 0.9)), Math.round(alpha * 0.5) + 1);
                this.gl.setStyle(this.polarLayers().heat ? pairLift(polarRgba, n, measured) : { lift: 1, liftAt: 2 });
                this.gl.setShown(null);
                this.gl.setColors(polarRgba);
                return;
            }
            const placed = this.places ? this.places.colors(n, alpha) : null;
            if (placed) {
                this.gl.setStyle(pairLift(placed, n, alpha));
                this.gl.setShown(null);
                this.gl.setColors(placed);
                return;
            }
            const paired = this.pair ? this.pairColors(n, alpha) : (this.pairMask = null);
            const about = this.tissue && this.pair && this.pair.meta.tool === "interaction" ? Math.round(alpha * PAIR_PALE_FROM) : alpha;
            this.gl.setStyle(paired ? pairLift(paired, n, about) : { lift: 1, liftAt: 2 });
            if (paired) {
                this.gl.setShown(null);
                this.gl.setColors(paired);
                return;
            }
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
                const range = this.colorRange(meta.range);
                const lo = at(range[0]);
                const hi = at(range[1]);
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
                    if (this.places) this.places.hover(!this.live.poly && (e.target === this.canvas || e.target === this.plot) ? p : null);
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
                if (this.places) this.places.hover(null);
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
            // In a step the wheel scrolls the notebook until the map is clicked in (then it zooms, until the pointer
            // leaves); a pinch, or Ctrl / Cmd, always zooms. In a large view there is nothing to scroll (2026-12-29).
            this.plot.addEventListener("pointerdown", () => { this.engaged = true; });
            this.plot.addEventListener("pointerleave", () => { this.engaged = false; });
            this.plot.addEventListener("wheel", (e) => {
                if (!this.gl) return;
                if (!this.engaged && !e.ctrlKey && !e.metaKey && this.plot.closest(".sm-cell")) return;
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
            if (this.places) this.places.outline(g);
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
                const said = this.lengths();
                const scale = this.gl.unitsPerPixel() * said.scale; // µm (or units) per CSS pixel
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
                    // Over an image the heat key and the polarization key stand above the scale bar, clear of the layers.
                    [this.heatKey, this.polarKey].forEach((key) => {
                        if (!key) return;
                        const keyW = key.hidden ? 0 : key.offsetWidth;
                        const keyMeets = left && layers && 10 + keyW + 8 > at;
                        key.style.bottom = left ? Math.max(hgt - y0 + 24, keyMeets ? layers.offsetHeight + 18 : 0) + "px" : "";
                    });
                    g.fillStyle = dark ? "rgba(255,255,255,0.9)" : "#2b324b";
                    g.fillRect(x1 - px, y0 - 3, px, 3);
                    g.fillStyle = inkText;
                    g.textBaseline = "bottom";
                    g.textAlign = left ? "left" : "right";
                    g.fillText(fmtLength(bar) + " " + said.unit, left ? x1 - px : x1, y0 - 6);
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
            const named = this.pairLegendTitle(meta);
            // A colour of the page's own (`extraColors`) says what it is in `title`; its `column` is only its key.
            const viewed = ownColor(this.scatter);
            const title = named ? named.title : viewed && viewed.value === this.state.column ? viewed.label : meta.title || meta.column;
            if (this.legendSec) {
                this.legendSec.setTitle(title);
                this.legendSec.setCount(meta.kind === "category" ? meta.categories.length + (meta.missing ? 1 : 0) : "");
                this.legendSec.setActions([]);
            }
            legend.classList.toggle("is-collapsed", collapsed);
            legend.classList.toggle("is-scale", meta.kind !== "category");
            const n = this.gl ? this.gl.n : 0;
            if (meta.kind !== "category") {
                const k = this.colorScale(), log1 = (v) => Math.log1p(Math.max(0, v) / k);
                const [lo, hi] = this.colorRange(meta.range).map((v) => v * k);
                const digits = Math.abs(hi - lo) >= 100 ? 0 : Math.abs(hi - lo) >= 10 ? 1 : 2;
                const log = this.logScale();
                const own = viewed && viewed.value === this.state.column ? this.scatter : null;
                legend.setAttribute("data-tip", title + "|" + "|" + (meta.marker ? "marker, " : "")
                    + (own && own.color_range ? "the range the step read" : "1st–99th percentile")
                    + (log ? ", log scale" : ""));
                const means = this.selectionMeans();
                legend.classList.toggle("has-sel", Boolean(means));
                const ramp = h("span.sm-emb-ramp", { "data-cmap": this.cmapName(),
                    style: { background: "linear-gradient(90deg," + this.rampStops().join(",") + ")" } });
                if (log) logTicks(lo, hi).forEach((t) => {
                    // Placed by log1p, labelled in real units; the two ends are labelled beside the ramp.
                    const at = (log1(t) - log1(lo)) / ((log1(hi) - log1(lo)) || 1);
                    if (at > 0.12 && at < 0.88) ramp.append(h("span.sm-emb-tick", { style: { left: (at * 100).toFixed(1) + "%" } }, tickText(t)));
                });
                // A pair map switches Linear | Log: its linear scale is ticked as well, so the switch shows on the
                // legend (where the middle values sit) as well as on the cells.
                else if (this.hasPair()) linearTicks(lo, hi).forEach((t) => {
                    const at = (t - lo) / ((hi - lo) || 1);
                    if (at > 0.12 && at < 0.88) ramp.append(h("span.sm-emb-tick", { style: { left: (at * 100).toFixed(1) + "%" } }, tickText(t)));
                });
                ramp.classList.toggle("has-ticks", ramp.children.length > 0);
                append(legend, named
                        ? h("span.sm-emb-scale-name.is-words", null, named.scale, h("span.sm-emb-scale-kind", null, log ? " · log scale" : " · linear scale"))
                        : own && this.legendSec ? h("span.sm-emb-scale-name.is-words", null, own.color_note || "")
                        : h("span.sm-emb-scale-name", null, title, meta.layer && meta.layer !== "X" ? h("span.sm-emb-scale-kind", null, " · " + meta.layer + " layer") : null),
                    h("span.sm-emb-scale-end", null, String(Number(lo.toFixed(digits)))),
                    ramp,
                    h("span.sm-emb-scale-end", null, String(Number(hi.toFixed(digits)))),
                    means ? h("span.sm-emb-scale-sel", null, h("strong", null, fmt(means.count) + " selected"),
                        " · mean " + fmtValue(means.selected * k) + " · " + (means.of || "all") + " " + fmtValue(means.all * k)) : null);
                // A pair map's range is the person's to set, under the scale.
                const adjust = this.scaleAdjust(meta, log);
                legend.classList.toggle("has-adjust", Boolean(adjust));
                if (adjust) legend.append(adjust);
                this.legendSel = this.selVersion;
                return;
            }
            this.legendSel = this.selVersion;
            // A colour of the page's own (`extraColors`) is not a column: a new colour for one of its groups goes
            // to the page (`recolor(column, code, hex)`), which keeps it; nothing is saved as a column's colour.
            const extra = this.o.extraColors;
            const mine = Boolean(extra && extra.owns(meta.column));
            const colors = !this.glass && !mine && window.ScimapColors;
            const own = !this.glass && mine && extra.recolor ? (code, hex) => {
                extra.recolor(meta.column, code, hex);
                this.takeColor({ column: meta.column, category: meta.categories[code], color: hex });
            } : null;
            fillLegend(legend, meta, {
                n, hidden: this.hiddenSet(), collapsed, glass: this.glass, sel: this.selectionByGroup(), here: this.imageByGroup(),
                onFold: () => { this.saveSettings({ legend: collapsed }); this.paintLegend(); },
                onAll: (codes) => this.setHidden(codes),
                onColor: own || (colors ? (code, hex) => colors.save(meta.column, meta.categories[code], hex, this.root) : null),
            });
            if (this.legendSec) {
                // The section's header is the legend's title; its hide-or-show-all eye goes beside it.
                const head = legend.querySelector(".sm-emb-legend-head");
                const all = head && head.querySelector(".sm-emb-legend-all");
                this.legendSec.setActions(all ? [all] : []);
                if (head) head.remove();
            }
            // A pair of two types: the others are faint on the map, and so in the legend.
            const spec = this.hasPair() ? this.pairSpec() : null;
            const placed = this.placesSpec();
            const two = placed && placed.key ? new Set([placed.a, placed.b].filter(Boolean).map(String))
                : spec && spec.from && spec.to && meta.column === this.scatter.color ? new Set([String(spec.from), String(spec.to)]) : null;
            legend.querySelectorAll(".sm-emb-legend-row").forEach((row) => {
                const code = Number(row.dataset.code);
                row.classList.toggle("is-aside", Boolean(two) && !two.has(String(meta.categories[code])));
            });
        }

        /** A distance map's legend says what its colour is, not the stored column's name. */
        pairLegendTitle(meta) {
            const p = this.pair;
            if (!p || !this.hasPair() || meta.kind === "category" || p.meta.tool !== "distance" || !p.spec.to) return null;
            return { title: "To the nearest " + p.spec.to, scale: "Distance (" + this.lengths().unit + ")" };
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
            if (this.places) { this.paintPairChip(); this.paintPairNote(); }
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

        /** The cells of the one image on screen per group of the category colour, as `selectionByGroup` counts a
         *  selection: {counts, total, name}. Only where the page asks (`countImage`: View data's Spatial) and the
         *  map shows one image of several; else null, and the legend counts the whole data. */
        imageByGroup() {
            const meta = this.colorMeta, values = this.colorValues, gl = this.gl;
            if (!this.oneImageOfMany() || !meta || meta.kind !== "category" || !values) return null;
            const size = meta.categories.length;
            const counts = new Uint32Array(size + 1);
            for (let i = 0; i < gl.n; i += 1) {
                if (Number.isNaN(gl.xy[2 * i]) || Number.isNaN(gl.xy[2 * i + 1])) continue;
                counts[values[i] < size ? values[i] : size] += 1;
            }
            return { counts, total: gl.placed, name: this.state.image };
        }

        /** The legend counts the image on screen (`countImage`), and the map shows one of several. */
        oneImageOfMany() {
            const gl = this.gl;
            return Boolean(this.o.countImage && gl && gl.xy && gl.placed < gl.n && this.isSpatial() && this.state.image);
        }

        /** For a number colour: the mean of the selected cells and of all (of the one image on screen, where the
         *  legend counts that), over the cells with a value; null with no selection. */
        selectionMeans() {
            const meta = this.colorMeta;
            const values = this.colorValues;
            if (!meta || meta.kind === "category" || !values || !this.rows || !this.count1()) return null;
            const xy = this.oneImageOfMany && this.oneImageOfMany() ? this.gl.xy : null;
            if (!this.allMean || this.allMean.values !== values || this.allMean.xy !== xy) {
                let s = 0;
                let c = 0;
                for (let i = 0; i < values.length; i += 1) {
                    const v = values[i];
                    if (v === v && (!xy || xy[2 * i] === xy[2 * i])) { s += v; c += 1; }
                }
                this.allMean = { values, xy, mean: c ? s / c : NaN };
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
            return { count: k, selected: c ? s / c : NaN, all: this.allMean.mean, ...(xy ? { of: this.state.image } : {}) };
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
                return { column: meta.title || meta.column, text: missing ? meta.missingLabel || "No value" : (meta.says || {})[meta.categories[code]] || meta.categories[code],
                         swatch: missing ? null : meta.colors[code], detail: null };
            }
            const layer = this.state.layer && this.state.column === (this.scatter && this.scatter.color) ? this.state.layer : null;
            const detail = [meta.marker ? "marker" : null, layer].filter(Boolean).join(", ");
            const k = this.colorScale(), length = k !== 1 || (this.scatter && this.scatter.color_length);
            return { column: meta.column, text: fmtValue(values[i] * k) + (length && values[i] === values[i] ? " " + this.lengths().unit : ""),
                     swatch: null, detail: detail || null };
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
            const polarNode = this.polar && this.polar.at.has(i) ? h("div.sm-emb-inspect-polar") : null;
            if (polarNode) card.insertBefore(polarNode, idNode);
            card.classList.toggle("is-pinned", Boolean(pinned));
            card.hidden = false;
            this.placeCard();
            this.fillCellId(i, idNode);
            if (polarNode) this.fillPolarCell(i, polarNode);
        }

        /** A cell's polarization on the card: at once from its four bytes, then the exact numbers the server
         *  keeps (the bytes round the angle to 1.4°). */
        fillPolarCell(i, node) {
            const p = this.polar;
            const P = window.ScimapPolar;
            const fig = (v) => String(Number(Number(v).toPrecision(2)));
            const put = (c) => {
                if (this.inspect.hit !== i || !node.isConnected) return;
                node.textContent = "";
                const deg = Math.round(((Math.atan2(c.v, c.u) * 180) / Math.PI + 360) % 360);
                const row = (k, v) => h("div.sm-emb-inspect-row", null, h("span.sm-emb-inspect-k", null, k), h("span.sm-emb-inspect-v", null, v));
                node.append(row(p.meta.marker + " points", deg + "° (0° right, 90° down)"),
                    row("Strength", c.strength === null || c.strength === undefined ? "–" : fig(c.strength)));
                if (p.meta.tested) {
                    const cos = c.cos !== undefined ? c.cos : c.toward;
                    const touch = p.meta.direction === "contact";
                    const way = cos === null || cos === undefined ? (touch ? "touches none" : "none in reach")
                        : Math.abs(cos) < 0.005 ? "0 (across)" : cos.toFixed(2) + (cos > 0 ? " (toward)" : " (away)");
                    node.append(row(touch ? "Toward where it touches " + (p.spec.to || "a target") : "Toward nearest " + (p.spec.to || "target"), way));
                    if (touch && c.border !== null && c.border !== undefined) node.append(row("Shared border", fig(c.border) + " px of outline"));
                }
                this.placeCard();
            };
            put(P.decode(p.pol, p.at.get(i), p.meta));
            clearTimeout(this.polarTimer);
            this.polarTimer = setTimeout(async () => {
                try {
                    const c = await this.data.polarCell(this.o.cell, this.state.image || "", p.spec, i);
                    if (c && c.measured) put(c);
                } catch (err) { /* the bytes already said it */ }
            }, 150);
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
            // Whole inside the plot: beside a control low in the sidebar it ran out of the plot's bottom.
            card.style.top = Math.max(6, Math.min(box.height - c.height - 6, top)) + "px";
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
            // A second press closes it.
            if (!(this.pop && this.popView === "help")) window.PlexoraTelemetry?.use?.("notebook.help.open");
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
            const pair = this.pair && this.pair.spec;
            if (pair && (pair.from || pair.to) && !(this.rows && this.count1() > 0)) {
                // The pair as this map draws it: the viewer colours the same cells the same way (Cell Explorer),
                // with the same lines and density, and the distance colours on the same scale and colour map.
                delete body.column;
                delete body.focus;
                body.pair = { from: pair.from || null, to: pair.to || null, links: Boolean(pair.links),
                    density: Boolean(pair.density), near: pair.near || null,
                    scale: (this.scatter && this.scatter.scale) || "linear",
                    range: this.colorRange((meta && meta.kind === "number" && meta.range) || this.pair.meta.range || null),
                    stops: this.rampStops() };
            }
            const polar = this.polarSpec();
            if (polar && polar.marker && !(this.rows && this.count1() > 0)) {
                // Cell polarization as this map draws it: the viewer colours the same cells and draws the arrows
                // with the same marker, pair, layers and sliders (overlay kind "polar").
                delete body.column;
                delete body.focus;
                delete body.pair;
                body.polar = { marker: polar.marker, from: polar.from || null, to: polar.to || null,
                    layers: polar.layers || "vectors", color: polar.color || "strength",
                    scale: this.polarNum("scale", 1), opacity: this.polarNum("opacity", 0.9), min: this.polarNum("min", 0) };
            }
            if (this.rows && this.count1() > 0) { body.cells = bitmaskBase64(this.rows); body.selection = true; }
            ws.openMapInViewer(this.o.cell || null, body, await this.viewNote());
        }

        /** What this map shows now, for a step that sends the person to gate (Cell types' Edit gates): the image,
         *  its viewer project, the channels on screen (`nuclear` the image's nuclear stain) and the view note. */
        async looking() {
            const frame = this.tissue ? this.tissue.frame : null;
            const channels = this.tissue ? (this.imageState.channels || []).filter((c) => c.visible !== false).map((c) => c.name) : [];
            return { image: this.state.image || null, project: frame ? frame.project || null : null,
                nuclear: frame ? frame.nuclear || null : null, channels, note: this.tissue ? await this.viewNote() : null };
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
                    body.append(h("div.sm-emb-pop-group", null, "By " + (meta.title || meta.column)));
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
                    // The share of the selection each image holds, the most first: an island of one image shows at once.
                    body.append(h("div.sm-emb-pop-group", null, "By image"));
                    const held = this.identity.projects.map((p, i) => ({ p, n: this.perImage[i], of: this.totals[i] }))
                        .filter((q) => q.n).sort((a, b) => b.n - a.n);
                    held.slice(0, 12).forEach((q) => {
                        const said = fmt(q.n) + " selected, " + pct(q.n, q.of) + " of this image's cells";
                        body.append(h("div.sm-emb-bar-row", { title: q.p + ": " + said },
                            h("span.sm-emb-swatch"),
                            h("span.sm-emb-bar-name", null, q.p),
                            h("span.sm-emb-bar-track", null, h("span", { style: { width: (100 * q.n / this.selected).toFixed(1) + "%", background: "#4e79a7" } })),
                            h("span.sm-emb-bar-v", null, pct(q.n, this.selected))));
                    });
                    if (held.length > 12) body.append(h("div.sm-emb-pop-note", null, "and " + fmt(held.length - 12) + " more images"));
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
        /** Nodes right after Tissue map | Image overlay (Cell types' Edit gates), else after Color by. */
        setBeside(nodes) {
            if (!this.bar) return;
            (this.besideNodes || []).forEach((node) => node.remove());
            this.besideNodes = (nodes || []).filter(Boolean);
            let after = this.imageMode ? (this.imageMode.linkNode || this.imageMode.node) : this.colorSelect;
            if (!after || after.parentNode !== this.bar) after = null;
            this.besideNodes.forEach((node) => {
                this.bar.insertBefore(node, after ? after.nextSibling : this.bar.firstChild);
                after = node;
            });
        }

        /** What the map is of, chosen on it (scimapViews.js `subjects`): first on the bar, before Color by. */
        setSubjects(nodes) {
            if (!this.bar) return;
            (this.subjectNodes || []).forEach((node) => node.remove());
            this.subjectNodes = (nodes || []).filter(Boolean);
            const lead = this.bar.querySelector(".sm-emb-lead");
            this.subjectNodes.forEach((node) => this.bar.insertBefore(node, lead ? lead.nextSibling : this.colorLabel || this.bar.firstChild));
        }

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
            if (this.pairNote && this.legendCol && this.pairNote.parentNode === this.legendCol) this.legendCol.append(this.pairNote);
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
                this.scrollBack = scrollSpot(this.root);
                this.placeholder = h("div.sm-emb-placeholder", { style: { height: this.root.offsetHeight + "px" } });
                this.root.before(this.placeholder);
                document.body.append(this.root);
                this.plot.focus({ preventScroll: true });
            } else if (this.placeholder) {
                this.placeholder.replaceWith(this.root);
                this.placeholder = null;
                if (this.scrollBack) this.scrollBack();
                this.scrollBack = null;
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
            cancelAnimationFrame(this.polarFrame || 0);
            clearTimeout(this.polarTimer);
            this.togglePolarPanel(false);
            if (this.polar && this.polar.fields) this.polar.fields.destroy();
            this.polar = null;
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
                                     onSelection: options.onSelection || embed.o.onSelection,
                                     onPairPick: options.onPairPick, onPairOpt: options.onPairOpt, onPolarPick: options.onPolarPick,
                                     onOverlay: options.onOverlay || embed.o.onOverlay,
                                     onImageMode: options.onImageMode || embed.o.onImageMode,
                                     onImageSwitch: options.onImageSwitch || null });
            if (options.scatter) embed.setScatter(options.scatter);
            // The step's color was set elsewhere (the assistant, an undo): the plot follows it.
            else if (options.color && options.color !== embed.o.color) {
                embed.o.color = options.color;
                if (options.color !== embed.state.column) embed.setColumn(options.color);
            }
        }
        if (options.leading || options.trailing) embed.setBarExtras(options.leading, options.trailing);
        if (options.beside || embed.besideNodes) embed.setBeside(options.beside);
        if ((options.subjects || []).length || embed.subjectNodes) embed.setSubjects(options.subjects);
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

    /** The map on the page kept under a key starting `prefix` (a step's id and ":"), one showing its image first. */
    function find(prefix) {
        let best = null;
        for (const [k, e] of kept) {
            if (!k.startsWith(prefix) || !e.root.isConnected) continue;
            if (e.tissue) return e;
            best = best || e;
        }
        return best;
    }

    function forget(prefix) {
        for (const [k, e] of kept) {
            if (k.startsWith(prefix)) { e.destroy(); kept.delete(k); }
        }
    }

    return { Embed, Data, mount, forget, find, create: (options) => new Embed(options), unpack, bitmaskBase64, fillLegend,
             IMAGE_DOTS: { floor: IMAGE_DOT_FLOOR, fill: IMAGE_DOT_FILL }, viewNoteOf, densitySurface, nearCounts };
})();
