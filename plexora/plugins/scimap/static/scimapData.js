// View data: the notebook's AnnData, to look at and never to change.
//
// A sheet over the notebook with four tabs (View data is for viewing; the
// notebook is for analysis):
//   Overview       what the data holds and what has been done to it (scimapDataOverview.js)
//   Data           the AnnData block by block (this file)
//   Spatial        the cells where they are in the tissue (scimapDataSpatial.js)
//   Distributions  the values of markers and numeric columns (scimapDataDist.js)
// A tab draws, and reads from the server, only when it is first opened. The
// data switcher, the colours and a selection made on the tissue are shared by
// all four; nothing they do is kept in the file.
//
// The Data tab. On the left the object as the AnnData figure
// draws it: var across the top, obs down the left, X in the middle with its
// layers stacked behind it, obsm and obsp beside obs, varm above var, uns
// underneath. Each block is a button with its shape and the steps that made
// it. On the right the chosen block: obs and var as tables with column
// search, a type and a summary per column; X, its layers and the embeddings
// as a numeric window; a graph as its stored pairs; uns as a tree that opens
// a level at a time. Nothing here filters rows or edits a value.
//
// Read through the server (server/dataview.py, SCIMAP Pro's io.describeData
// and io.readWindow). Until a SCIMAP Pro that has them is installed, the
// map is drawn from what the notebook already knows of the prepared file and
// the table says what it waits for.
//
// Public: ScimapData.open(workspace, {dataId, tab}) -> {close, switchTo, show}
window.ScimapData = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const fmtCount = (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : window.ScimapDom.n(v));
    const exact = (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : window.ScimapDom.n(v));

    let current = null;

    //: The tabs, in order; `need` says what a tab needs from the data to be offered.
    const TABS = [
        { value: "overview", label: "Overview", icon: "info" },
        { value: "data", label: "Data", icon: "table" },
        { value: "spatial", label: "Spatial", icon: "scatter", need: "positions" },
        { value: "dist", label: "Distributions", icon: "bars" },
        { value: "abund", label: "Abundance", icon: "grouped" },
    ];
    // Where View data was left, per notebook and across visits (owner 2026-12-04): the tab, the Data
    // tab's block and sort. The other tabs keep their own settings the same way (scimapDataDist.js, ...).
    const STATE_KEY = "plexora:scimap-dv:";
    const keptState = (nb) => { try { return JSON.parse(localStorage.getItem(STATE_KEY + nb) || "{}") || {}; } catch (_) { return {}; } };
    const keepState = (nb, patch) => {
        try { localStorage.setItem(STATE_KEY + nb, JSON.stringify(Object.assign(keptState(nb), patch))); } catch (_) { /* private mode */ }
    };
    // Open when the page was left, for this browser tab only (as the Subsets and ROIs sheets): a reload opens it again.
    const OPEN_KEY = (nb) => "plexora:scimap-dv-open:" + nb;
    function keepOpen(nb, dataId) {
        try { if (dataId) sessionStorage.setItem(OPEN_KEY(nb), JSON.stringify({ dataId })); else sessionStorage.removeItem(OPEN_KEY(nb)); } catch (_) { /* not kept */ }
    }
    /** The page was reloaded with View data open: it opens again, on its data and its tab. */
    function restore(ws) {
        let kept = null;
        try { kept = JSON.parse(sessionStorage.getItem(OPEN_KEY(ws.notebookId)) || "null"); } catch (_) { kept = null; }
        if (!kept || current || !((ws.view || {}).working || {}).exists) return;
        // On the data the top bar names now, not the data it was left on.
        const bar = typeof ws.dataEntry === "function" ? ws.dataEntry() : null;
        const want = bar && !bar.building ? bar.id : kept.dataId;
        const known = (ws.view.data || []).some((d) => !d.missing && d.id === want);
        open(ws, { dataId: known ? want : undefined });
    }

    const WORDS = {
        obs: ["obs", "One row per cell: what each cell is and where (its image, position, labels the steps added)."],
        var: ["var", "One row per marker or gene, with what is known about it."],
        X: ["X", "The values: one row per cell, one column per marker or gene."],
        raw: ["raw", "The values as they were read, kept beside X."],
        layers: ["layer", "Another version of the values, the same shape as X."],
        obsm: ["obsm", "Several numbers per cell, such as positions or an embedding (UMAP, PCA)."],
        obsp: ["obsp", "A cell-by-cell graph, such as the neighbors of each cell; stored as pairs."],
        varm: ["varm", "Several numbers per marker, such as the loadings of a PCA."],
        uns: ["uns", "Everything else: settings, colors and the records of each step."],
    };

    // -- requests ----------------------------------------------------------------

    async function call(method, path, body) {
        const API = window.ScimapApi;
        const response = await fetch(API.url(path), { method, headers: body === undefined ? {} : { "Content-Type": "application/json" },
            body: body === undefined ? undefined : JSON.stringify(body) });
        let payload = null;
        try { payload = await response.json(); } catch (_) { payload = null; }
        if (!response.ok || (payload && payload.success === false)) throw new API.Refusal(response.status, payload);
        return payload || {};
    }

    // -- the structure, made regular -----------------------------------------------

    function listOf(value) {
        if (!value) return [];
        if (Array.isArray(value)) return value.map((e) => (typeof e === "string" ? { name: e } : Object.assign({}, e)));
        if (typeof value === "object") {
            return Object.entries(value).map(([k, v]) => Object.assign({ name: k }, v && typeof v === "object" && !Array.isArray(v) ? v : { shape: Array.isArray(v) ? v : null }));
        }
        return [];
    }

    function shapeOf(entry) {
        if (!entry) return null;
        if (Array.isArray(entry)) return entry;
        if (Array.isArray(entry.shape)) return entry.shape;
        if (entry.n_obs !== undefined && entry.n_vars !== undefined) return [entry.n_obs, entry.n_vars];
        return null;
    }

    /** The server's description, with every block in one form. */
    function normalize(s, working) {
        const st = s || {};
        const obs = st.obs || {};
        const vr = st.var || {};
        const X = st.X || st.x || {};
        const xs = shapeOf(X) || [obs.n, vr.n];
        const uns = st.uns || {};
        let unsKeys = [];
        if (uns.children && typeof uns.children === "object") unsKeys = listOf(uns.children);
        else if (Array.isArray(uns.keys)) unsKeys = uns.keys.map((k) => (typeof k === "string" ? { name: k } : k));
        else if (Array.isArray(uns)) unsKeys = listOf(uns);
        else if (typeof uns === "object") unsKeys = listOf(Object.fromEntries(Object.entries(uns).filter(([k]) => !["n", "kind", "type"].includes(k))));
        const layers = listOf(st.layers).filter((l) => l.name !== null && l.name !== undefined && l.name !== "X" && l.name !== "None");
        return {
            obs: { n: obs.n !== undefined ? obs.n : xs[0], columns: obs.columns || [] },
            var: { n: vr.n !== undefined ? vr.n : xs[1], columns: vr.columns || [], names: vr.names || vr.index || null },
            X: { shape: xs, dtype: X.dtype, sparse: X.sparse || X.format === "csr" || X.format === "csc", made_by: X.made_by },
            raw: st.raw ? { shape: shapeOf(st.raw), dtype: (st.raw || {}).dtype } : null,
            layers, obsm: listOf(st.obsm), obsp: listOf(st.obsp), varm: listOf(st.varm), uns: unsKeys,
            markers: (working && working.markers) || [],
        };
    }

    /** What the notebook knows of the file already, for a SCIMAP Pro without io.describeData. */
    function fromWorking(working, entry) {
        const w = working || {};
        const n = entry && entry.n_cells !== undefined && entry.n_cells !== null ? entry.n_cells : w.n_cells;
        const markers = w.markers || [];
        const roles = { [w.image_column]: "image", [w.x_column]: "x", [w.y_column]: "y" };
        return {
            obs: { n, columns: (w.columns || []).map((c) => ({ name: c.name, kind: c.kind, n_categories: c.n, role: roles[c.name] })) },
            var: { n: markers.length, columns: [], names: markers },
            X: { shape: [n, markers.length] },
            raw: w.raw ? { shape: [n, markers.length] } : null,
            layers: (w.layers || []).filter((l) => l !== "X" && l !== "raw").map((l) => ({ name: l, shape: [n, markers.length] })),
            obsm: (w.obsm || []).map((k) => ({ name: k })),
            obsp: [], varm: [],
            uns: (w.uns || []).map((k) => ({ name: k })),
            markers,
            partial: true,
        };
    }

    function dims(shape) {
        if (!shape || shape.length < 2 || shape[0] === undefined || shape[0] === null) return "";
        return exact(shape[0]) + " × " + exact(shape[1]);
    }

    function made(list) {
        const steps = Array.from(new Set((list || []).map((c) => c && c.made_by).filter(Boolean)));
        return steps;
    }

    // -- the sheet ------------------------------------------------------------------

    function open(ws, options) {
        ws = ws || window.__scimap;
        if (!ws || !ws.view) return null;
        const o = options || {};
        if (current) { current.switchTo(o.dataId || current.dataId); if (o.tab) current.show(o.tab); return current; }
        const working = ws.view.working || {};
        if (!working.exists) { ws.toast("Prepare the data first; View data shows what it made."); return null; }

        const nbKey = ws.view.notebook.id;
        const was = keptState(nbKey);
        keepOpen(nbKey, o.dataId || ws.view.notebook.data_current || "main");
        const state = { dataId: o.dataId || ws.view.notebook.data_current || "main", block: was.block || "obs", s: null, error: null,
            fallback: false, search: "", sort: was.sort || null, table: null, seq: 0 };
        // On the notebook's sheet (scimapSheet.js): under the header, over both sidebars; it rises in and falls out.
        const title = window.ScimapSheet.title(icon("database", "sm"), "View data", "Read-only",
            ws.compass("data"));
        const switcher = h("button.sm-dv-switch", { type: "button", "aria-haspopup": "listbox", "aria-label": "Data to view",
            onclick: () => pickData() });
        const shut = h("button.sm-icon-btn.sm-sheet-x", { type: "button", "aria-label": "Close View data", "data-tooltip": "Close  Esc",
            onclick: () => close() }, icon("x"));
        const map = h("aside.sm-dv-map", { "aria-label": "The parts of the AnnData" });
        const pane = h("main.sm-dv-pane");
        // What the tabs share: the data, a selection made on the tissue, and a way to hear of either changing.
        const listeners = new Set();
        const shared = {
            ws, call, working,
            nbId: ws.view.notebook.id,
            get dataId() { return state.dataId; },
            entryOf: (id) => entryOf(id),
            selection: null, // {rows: Int32Array, image, count} from the Spatial tab, or null
            setSelection(sel) { shared.selection = sel && sel.count ? sel : null; emit("selection"); paintSelChip(); },
            on(fn) { listeners.add(fn); return () => listeners.delete(fn); },
            show: (tab) => show(tab),
            /** What the data open here holds (GET dataview/structure): its blocks, and its own label columns with
             *  their groups, colors and roles -- a subset has columns All cells does not. */
            about: (id) => call("GET", "/api/notebooks/" + encodeURIComponent(ws.view.notebook.id) + "/dataview/structure?data=" + encodeURIComponent(id || state.dataId)),
            // A tab that cannot be used now is greyed in the bar, with the reason (Abundance before any gate).
            tabDisabled: (value, reason) => tabs.setDisabled(value, reason || null),
        };
        const emit = (what) => listeners.forEach((fn) => { try { fn(what); } catch (err) { console.error(err); } }); // eslint-disable-line no-console
        const hasPositions = Boolean(working.x_column && working.y_column) || (working.obsm || []).includes("spatial");
        const offered = (t) => !t.need || (t.need === "positions" && hasPositions);
        const panes = {};
        const built = {};
        TABS.forEach((t) => { panes[t.value] = h("div.sm-dv-tab", { "data-tab": t.value, role: "tabpanel", hidden: true }); });
        panes.data.append(h("div.sm-dv-body", null, map, pane));
        let tab = null;
        const tabs = window.ScimapUi.segmented({ label: "View data", className: "sm-dv-tabs", fit: true,
            choices: TABS.map((t) => ({ value: t.value, label: t.label, icon: t.icon,
                disabled: offered(t) ? null : "These cells have no positions in the tissue." })), value: "overview",
            onChange: (v) => show(v) });
        // Clearing goes through the map when it is open: the selection is the viewer's too (PlexoraCellSelection).
        const selChip = h("button.sm-dv-selchip", { type: "button", hidden: true, "data-tooltip": "Cells selected on the tissue. Click to clear.",
            onclick: () => (shared.clearSelection ? shared.clearSelection() : shared.setSelection(null)) });
        function paintSelChip() {
            const sel = shared.selection;
            selChip.hidden = !sel;
            selChip.innerHTML = "";
            if (sel) selChip.append(icon("lasso", "xs"), h("span", null, fmtCount(sel.count) + " selected"), icon("x", "xs"));
        }
        const sheet = window.ScimapSheet.open(ws, {
            // It grows out of the button that opened it and shrinks back into the top bar's button.
            label: "View data", cls: "sm-dv", origin: o.origin || null,
            closeTo: () => { const b = document.querySelector('.sm-tbtn[data-guide="tool:dataview"]'); return b && b.offsetParent ? b : null; },
            head: [title, tabs.node, h("span.sm-spacer"), selChip, h("span.sm-dv-switch-k", null, "Data"), switcher, shut],
            body: h("div.sm-dv-tabs-body", null, ...TABS.map((t) => panes[t.value])),
            focus: shut,
            onClose: () => {
                current = null;
                // Closed by hand: a reload no longer brings it back.
                keepOpen(nbKey, null);
                if (state.table) state.table.destroy();
                Object.values(built).forEach((b) => b && b.destroy && b.destroy());
                listeners.clear();
            },
        });

        /** Open a tab, building it the first time (its reads start then). */
        function show(value) {
            const t = TABS.find((x) => x.value === value && offered(x)) || TABS[0];
            if (tab === t.value) return;
            const was = tab;
            tab = t.value;
            tabs.set(tab);
            keepState(nbKey, { tab });
            Object.entries(panes).forEach(([k, node]) => { node.hidden = k !== tab; });
            const node = panes[tab];
            node.classList.remove("is-in");
            void node.offsetWidth; // restart the entrance
            node.classList.add("is-in");
            if (tab === "data") {
                if (!built.data) { built.data = { dataId: state.dataId }; load(); }
                else if (built.data.dataId !== state.dataId) { built.data.dataId = state.dataId; load(); }
            } else if (!built[tab]) {
                const make = { overview: window.ScimapDataOverview, spatial: window.ScimapDataSpatial, dist: window.ScimapDataDist, abund: window.ScimapDataAbundance }[tab];
                built[tab] = make ? make.mount(node, shared) : null;
            } else if (built[tab].shown) built[tab].shown();
            if (was && built[was] && built[was].hidden) built[was].hidden();
        }

        function close() {
            if (current) sheet.close();
        }

        function entryOf(id) {
            return (ws.view.data || []).find((d) => d.id === id) || (id === "main" ? { id: "main", name: "All cells", n_cells: working.n_cells } : null);
        }

        function paintSwitch() {
            const e = entryOf(state.dataId) || {};
            switcher.innerHTML = "";
            switcher.append(icon("layers", "xs"), h("span.sm-dv-switch-name", null, e.name || "All cells"),
                e.n_cells !== undefined && e.n_cells !== null ? h("span.sm-dv-switch-n", null, fmtCount(e.n_cells) + " cells") : null,
                h("span.sm-dv-switch-chev", null, icon("chevD", "xs")));
        }

        function pickData() {
            const items = (ws.view.data || []).filter((d) => !d.missing).map((d) => ({ value: d.id,
                label: d.name + (d.n_cells !== undefined && d.n_cells !== null ? " · " + fmtCount(d.n_cells) + " cells" : "") }));
            window.ScimapUi.pickList(switcher, { title: "Data", noun: "data", items, value: state.dataId,
                onChange: (v) => switchTo(v) });
        }

        function switchTo(id) {
            if (!id || id === state.dataId) return;
            state.dataId = id;
            keepOpen(nbKey, id);
            state.search = "";
            state.sort = null;
            // A selection belongs to the cells it was made on.
            shared.selection = null;
            paintSelChip();
            paintSwitch();
            if (tab === "data") { built.data = { dataId: id }; load(); }
            emit("data");
        }

        async function load() {
            const mine = ++state.seq;
            paintSwitch();
            map.innerHTML = "";
            map.append(h("div.sm-dv-loading", null, h("span.sm-spin"), "Reading the structure…"));
            pane.innerHTML = "";
            try {
                const a = await call("GET", "/api/notebooks/" + encodeURIComponent(ws.view.notebook.id) + "/dataview/structure?data=" + encodeURIComponent(state.dataId));
                if (mine !== state.seq || !current) return;
                state.s = normalize(a.structure, working);
                state.error = null;
                state.fallback = false;
            } catch (err) {
                if (mine !== state.seq || !current) return;
                state.error = err;
                state.fallback = true;
                state.s = fromWorking(working, entryOf(state.dataId));
            }
            if (!blockExists(state.block)) state.block = "obs";
            paintMap();
            paintPane();
        }

        function blockExists(block) {
            const s = state.s;
            if (!s) return false;
            if (["obs", "var", "X", "uns"].includes(block)) return true;
            if (block === "raw") return Boolean(s.raw);
            const [kind, name] = String(block).split("/");
            return (s[kind] || []).some((e) => String(e.name) === name);
        }

        function select(block) {
            if (state.block === block) return;
            state.block = block;
            state.search = "";
            state.sort = null;
            keepState(nbKey, { block, sort: null });
            paintMap();
            paintPane();
        }

        // -- the map: the AnnData figure, each block a button ------------------------

        function block(key, label, shape, extra, cls) {
            const on = state.block === key;
            return h("button.sm-dv-block" + (cls ? "." + cls : "") + (on ? ".is-on" : ""), { type: "button", "aria-pressed": String(on),
                "data-block": key, onclick: () => select(key) },
            h("span.sm-dv-block-name", null, label),
            shape ? h("span.sm-dv-block-shape", null, shape) : null,
            extra || null);
        }

        function tip(node, text) {
            node.setAttribute("data-tooltip", text);
            return node;
        }

        function madeChip(list) {
            const steps = made(list);
            if (!steps.length) return null;
            return h("span.sm-dv-made", { "data-tooltip": "Added by " + steps.join(", ") }, icon("history", "xs"),
                steps.length === 1 ? steps[0] : steps.length + " steps");
        }

        function paintMap() {
            const s = state.s;
            map.innerHTML = "";
            // Spatial RNA has genes where imaging has markers; the figure is the same.
            const vName = /^st-/.test(String((ws.view.data_type || {}).mode || "")) || (ws.view.data_type || {}).raw_counts ? "genes" : "markers";
            map.append(h("p.sm-dv-sum", null, h("strong", null, exact(s.obs.n)), " cells × ", h("strong", null, exact(s.var.n)), " " + vName));
            const grid = h("div.sm-dv-ad");
            // Row 1: varm over var.
            grid.append(h("div.sm-dv-cell.is-varm", null, s.varm.length ? s.varm.map((v) => block("varm/" + v.name, v.name, null, null, "is-chip")) : null));
            grid.append(h("div.sm-dv-cell.is-var", null, block("var", "var", s.partial ? exact(s.var.n) + " rows" : exact(s.var.n) + " × " + exact(s.var.columns.length), madeChip(s.var.columns), "is-var")));
            // Row 2: obsm and obsp, obs, X with its layers behind.
            const side = h("div.sm-dv-cell.is-side");
            s.obsm.forEach((m) => side.append(tip(block("obsm/" + m.name, m.name, null, null, "is-chip.is-obsm"),
                "obsm · " + m.name + (m.shape ? " · " + dims(m.shape) : "") + (m.made_by ? " · made by " + m.made_by : ""))));
            s.obsp.forEach((m) => side.append(tip(block("obsp/" + m.name, m.name, null, null, "is-chip.is-obsp"),
                "obsp · " + m.name + ", a cell-by-cell graph" + (m.made_by ? " · made by " + m.made_by : ""))));
            grid.append(side);
            grid.append(h("div.sm-dv-cell.is-obs", null, block("obs", "obs", exact(s.obs.n) + " × " + exact(s.obs.columns.length), madeChip(s.obs.columns), "is-obs")));
            const stack = h("div.sm-dv-cell.is-x");
            const behind = s.layers.slice(0, 3);
            // Custom properties cannot go through a style object: set them by name.
            const deck = h("div.sm-dv-deck");
            deck.style.setProperty("--layers", String(behind.length));
            behind.slice().reverse().forEach((l, k) => {
                const depth = behind.length - k;
                const on = state.block === "layers/" + l.name;
                const layer = h("button.sm-dv-layer" + (on ? ".is-on" : ""), { type: "button", "aria-pressed": String(on),
                    "data-tooltip": "Layer " + l.name + (l.made_by ? " · made by " + l.made_by : ""),
                    onclick: () => select("layers/" + l.name) }, h("span.sm-dv-layer-tab", null, l.name));
                layer.style.setProperty("--depth", String(depth));
                deck.append(layer);
            });
            deck.append(block("X", "X", dims(s.X.shape), h("span.sm-dv-block-sub", null,
                [s.X.dtype, s.X.sparse ? "sparse" : null].filter(Boolean).join(" · ") || null), "is-x"));
            stack.append(deck);
            if (s.layers.length || s.raw) {
                stack.append(h("div.sm-dv-chips", null,
                    s.raw ? block("raw", "raw", null, null, "is-chip") : null,
                    s.layers.map((l) => block("layers/" + l.name, l.name, null, null, "is-chip.is-layer"))));
            }
            grid.append(stack);
            // Row 3: uns.
            grid.append(h("div.sm-dv-cell.is-uns", null, block("uns", "uns", s.uns.length + (s.uns.length === 1 ? " key" : " keys"),
                h("span.sm-dv-block-sub", null, s.uns.slice(0, 4).map((u) => u.name).join(", ") + (s.uns.length > 4 ? "…" : "")), "is-uns")));
            map.append(grid);
            map.append(details());
        }

        function details() {
            const s = state.s;
            const [kind, name] = String(state.block).split("/");
            const words = WORDS[kind] || [kind, ""];
            let shape = "";
            let steps = [];
            if (kind === "obs") { shape = dims([s.obs.n, s.obs.columns.length]) + " columns"; steps = made(s.obs.columns); }
            else if (kind === "var") { shape = dims([s.var.n, s.var.columns.length]) + " columns"; steps = made(s.var.columns); }
            else if (kind === "X") shape = dims(s.X.shape);
            else if (kind === "raw" && s.raw) shape = dims(s.raw.shape);
            else {
                const e = (s[kind] || []).find((x) => String(x.name) === name) || {};
                shape = dims(e.shape) || "";
                if (e.made_by) steps = [e.made_by];
            }
            return h("div.sm-dv-about", null,
                h("div.sm-dv-about-head", null, h("code", null, name ? kind + "[\"" + name + "\"]" : kind), shape ? h("span", null, shape) : null),
                h("p", null, words[1]),
                steps.length ? h("p.sm-dv-about-made", null, icon("history", "xs"), "Added by " + steps.join(", ")) : null);
        }

        // -- the pane: the chosen block --------------------------------------------------

        function paintPane() {
            if (state.table) { state.table.destroy(); state.table = null; }
            if (window.ScimapUi) window.ScimapUi.close();
            pane.innerHTML = "";
            const s = state.s;
            const [kind, name] = String(state.block).split("/");
            const head = h("header.sm-dv-pane-head", null,
                h("div.sm-dv-pane-title", null, h("h2", null, name ? h("span", null, h("span.sm-muted", null, kind + " / "), name) : kind),
                    h("span.sm-dv-pane-shape", null, paneShape(kind, name))));
            pane.append(head);
            if (state.fallback) {
                const err = state.error || {};
                const known = window.ScimapError ? window.ScimapError.normalize(err) : { code: err.code };
                pane.append(h("div.sm-dv-wait", null, window.ScimapChecks.refusal(err, { ws, where: "step",
                    retry: known.code === "not_available" ? null : () => load() }),
                known.code === "not_available" ? h("p.sm-dv-wait-note", null, "The map on the left is drawn from what the notebook knows of the prepared file. " +
                    "The values open here once SCIMAP Pro is updated.") : null));
                if (kind === "obs" && s.obs.columns.length) pane.append(columnList(s.obs.columns));
                if ((kind === "var" || kind === "X" || kind === "layers" || kind === "raw") && s.markers.length) pane.append(nameList(s.markers));
                return;
            }
            if (kind === "uns") { pane.append(unsTree()); return; }
            if (kind === "obsp") { pane.append(graphTable(name)); return; }
            const spec = tableSpec(kind, name);
            const search = ["obs", "var", "X", "layers", "raw"].includes(kind) ? searchBox(spec) : null;
            if (search) head.append(search);
            const host = h("div.sm-dv-table");
            pane.append(host);
            mountTable(host, spec);
        }

        function paneShape(kind, name) {
            const s = state.s;
            if (kind === "obs") return exact(s.obs.n) + " cells · " + exact(s.obs.columns.length) + " columns";
            if (kind === "var") return exact(s.var.n) + " rows · " + exact(s.var.columns.length) + " columns";
            if (kind === "X") return dims(s.X.shape) + (s.X.dtype ? " · " + s.X.dtype : "");
            if (kind === "raw") return s.raw ? dims(s.raw.shape) : "";
            if (kind === "uns") return s.uns.length + (s.uns.length === 1 ? " key" : " keys");
            const e = (s[kind] || []).find((x) => String(x.name) === name) || {};
            return [dims(e.shape), e.dtype].filter(Boolean).join(" · ");
        }

        /** Rows, columns and how to read a window, for each kind of block. */
        function tableSpec(kind, name) {
            const s = state.s;
            const block = name ? kind + "/" + name : kind;
            if (kind === "obs" || kind === "var") {
                const cols = (kind === "obs" ? s.obs.columns : s.var.columns).map((c) => ({ name: c.name, dtype: c.dtype || c.kind,
                    kind: c.kind, role: c.role, made_by: c.made_by }));
                return { block, kind, columns: cols, rows: kind === "obs" ? s.obs.n : s.var.n, byName: true,
                    indexLabel: kind === "obs" ? "cell" : "name", summary: kind === "obs" };
            }
            if (kind === "X" || kind === "layers" || kind === "raw") {
                const names = s.var.names || s.markers;
                const ncol = (kind === "raw" && s.raw && s.raw.shape ? s.raw.shape[1] : s.X.shape[1]) || names.length;
                const cols = names.length === ncol ? names.map((m) => ({ name: m }))
                    : Array.from({ length: ncol || 0 }, (_, i) => ({ name: names[i] || String(i) }));
                return { block, kind, columns: cols, rows: s.obs.n, byName: names.length === ncol, numeric: true, indexLabel: "cell" };
            }
            const e = (s[kind] || []).find((x) => String(x.name) === name) || {};
            const width = e.shape && e.shape[1] ? e.shape[1] : 2;
            const rows = kind === "varm" ? s.var.n : s.obs.n;
            return { block, kind, columns: Array.from({ length: width }, (_, i) => ({ name: String(i), label: name + " " + (i + 1) })),
                rows, byName: false, numeric: true, indexLabel: kind === "varm" ? "name" : "cell" };
        }

        function searchBox(spec) {
            const box = window.ScimapKit.input({ icon: "search", placeholder: "Find a column", label: "Find a column", clearable: true, value: state.search });
            box.node.classList.add("sm-dv-search");
            let timer = null;
            box.input.addEventListener("input", () => {
                clearTimeout(timer);
                timer = setTimeout(() => {
                    state.search = box.input.value.trim();
                    const host = pane.querySelector(".sm-dv-table");
                    if (host) mountTable(host, spec);
                }, 160);
            });
            return box.node;
        }

        function mountTable(host, spec) {
            if (state.table) { state.table.destroy(); state.table = null; }
            host.innerHTML = "";
            const q = state.search.toLowerCase();
            const cols = q ? spec.columns.filter((c) => String(c.label || c.name).toLowerCase().includes(q)) : spec.columns;
            const nbId = ws.view.notebook.id;
            const fetchWindow = async (r0, r1, c0, c1) => {
                const body = { data: state.dataId, block: spec.block, start: r0, stop: r1 };
                if (spec.byName) body.columns = cols.slice(c0, c1).map((c) => c.name);
                else body.columns = { start: Number(cols[c0] ? cols[c0].name : c0), stop: Number(cols[c0] ? cols[c0].name : c0) + (c1 - c0) };
                if (state.sort && spec.kind === "obs") { body.sort = state.sort.column; body.descending = state.sort.descending; }
                const a = await call("POST", "/api/notebooks/" + encodeURIComponent(nbId) + "/dataview/table", body);
                return readWindow(a.window, body.columns);
            };
            const table = window.ScimapTable.create({
                columns: cols, rows: spec.rows, indexLabel: spec.indexLabel, numeric: spec.numeric,
                empty: q ? "No column matches “" + state.search + "”." : "This block has no columns.",
                fetch: fetchWindow,
                summary: spec.summary ? (col) => call("GET", "/api/notebooks/" + encodeURIComponent(nbId) + "/dataview/column?data=" +
                    encodeURIComponent(state.dataId) + "&name=" + encodeURIComponent(col.name)).then((a) => a.column) : null,
                sort: spec.kind === "obs" ? (column, descending) => {
                    state.sort = column ? { column, descending } : null;
                    keepState(nbKey, { sort: state.sort });
                    mountTable(host, spec);
                } : null,
                sorted: state.sort,
            });
            state.table = table;
            host.append(table.node);
            if (q) host.prepend(h("p.sm-dv-found", null, cols.length + " of " + spec.columns.length + " columns"));
        }

        /** A window from the server as `{rows: [[...]], index, total}`, whatever its layout. */
        function readWindow(w, asked) {
            const win = (w && w.window) || w || {};
            let rows = win.rows || win.data || win.values || win.X || [];
            const names = win.columns || win.var_names || win.names || (Array.isArray(asked) ? asked : null);
            if (rows && !Array.isArray(rows) && typeof rows === "object") {
                // Column-wise: {name: [values]}.
                const keys = Array.isArray(asked) ? asked : Object.keys(rows);
                const length = keys.length ? (rows[keys[0]] || []).length : 0;
                rows = Array.from({ length }, (_, i) => keys.map((k) => (rows[k] || [])[i]));
            } else if (Array.isArray(rows) && rows.length && rows[0] && typeof rows[0] === "object" && !Array.isArray(rows[0])) {
                // Row objects: [{name: value}].
                const keys = Array.isArray(asked) ? asked : (names || Object.keys(rows[0]));
                rows = rows.map((r) => keys.map((k) => r[k]));
            } else if (Array.isArray(asked) && Array.isArray(names) && names.length === (rows[0] || []).length && names.join() !== asked.join()) {
                // The columns came back in another order: put them in the asked one.
                const at = asked.map((k) => names.indexOf(k));
                rows = rows.map((r) => at.map((i) => (i < 0 ? undefined : r[i])));
            }
            const index = win.index || win.obs_names || win.row_names || win.rowNames || win.names_index || null;
            const total = win.total !== undefined ? win.total : win.n_rows !== undefined ? win.n_rows : win.nRows;
            return { rows, index, total };
        }

        function graphTable(name) {
            const host = h("div.sm-dv-table");
            const nbId = ws.view.notebook.id;
            const table = window.ScimapTable.create({
                columns: [{ name: "row", label: "Cell" }, { name: "col", label: "Neighbor" }, { name: "value", label: "Value" }],
                rows: 1, indexLabel: "#", numeric: true,
                fetch: async (r0, r1) => {
                    const a = await call("POST", "/api/notebooks/" + encodeURIComponent(nbId) + "/dataview/table",
                        { data: state.dataId, block: "obsp/" + name, start: r0, stop: Math.max(r1, r0 + 100) });
                    const w = (a.window && a.window.window) || a.window || {};
                    const r = w.row || w.rows_index || w.i || [];
                    const c = w.col || w.cols || w.j || [];
                    const v = w.value || w.values || w.data || [];
                    let rows = Array.isArray(w.rows) && Array.isArray(w.rows[0]) ? w.rows : r.map((x, k) => [x, c[k], v[k]]);
                    return { rows, index: rows.map((_, k) => r0 + k), total: w.total !== undefined ? w.total : w.nnz };
                },
            });
            state.table = table;
            host.append(table.node);
            return h("div.sm-dv-graph", null, h("p.sm-dv-found", null, "Each row is one pair of cells the graph joins, with its weight."), host);
        }

        // -- uns: a tree that opens a level at a time --

        function unsTree() {
            const s = state.s;
            const tree = h("div.sm-dv-tree", { role: "tree", "aria-label": "uns" });
            s.uns.forEach((u) => tree.append(treeNode(u, [String(u.name)], 0)));
            if (!s.uns.length) tree.append(h("p.sm-dv-found", null, "uns is empty."));
            return tree;
        }

        function treeNode(entry, path, depth) {
            const kind = entry.kind || entry.type || (entry.children ? "dict" : "");
            const branch = Boolean(entry.children || kind === "dict" || kind === "group" || (entry.n_children || entry.n || 0) > 0 && kind !== "array");
            const size = entry.n_children !== undefined ? entry.n_children + " keys" : entry.shape ? dims(entry.shape) || entry.shape.join(" × ")
                : entry.n !== undefined ? exact(entry.n) + (kind === "dict" ? " keys" : "") : "";
            const kids = h("div.sm-dv-tree-kids", { role: "group", hidden: true });
            const value = entry.value !== undefined ? h("span.sm-dv-tree-value", { title: String(entry.value) }, window.ScimapTable.text(entry.value)) : null;
            let opened = false;
            const toggle = h("button.sm-dv-tree-row", { type: "button", role: "treeitem", "aria-expanded": branch ? "false" : null,
                style: { paddingLeft: (10 + depth * 16) + "px" },
                onclick: async () => {
                    if (!branch && entry.value !== undefined) return;
                    opened = !opened;
                    toggle.setAttribute("aria-expanded", String(opened));
                    kids.hidden = !opened;
                    if (opened && !kids.childNodes.length) {
                        kids.append(h("div.sm-dv-tree-wait", { style: { paddingLeft: (34 + depth * 16) + "px" } }, h("span.sm-spin"), "Reading…"));
                        try {
                            const children = entry.children && typeof entry.children === "object" && Object.keys(entry.children).length
                                ? entry.children : await readUns(path);
                            kids.innerHTML = "";
                            const list = listOf(children && children.children ? children.children : children);
                            if (children && children.value !== undefined && !list.length) {
                                kids.append(h("div.sm-dv-tree-leaf", { style: { paddingLeft: (34 + depth * 16) + "px" } }, window.ScimapTable.text(children.value)));
                            }
                            list.forEach((c) => kids.append(treeNode(c, path.concat([String(c.name)]), depth + 1)));
                            if (!kids.childNodes.length) kids.append(h("div.sm-dv-tree-leaf.sm-muted", { style: { paddingLeft: (34 + depth * 16) + "px" } }, "Empty"));
                        } catch (err) {
                            kids.innerHTML = "";
                            kids.append(h("div.sm-dv-tree-leaf.is-err", { style: { paddingLeft: (34 + depth * 16) + "px" } }, icon("warning", "xs"), err.message));
                        }
                    }
                } },
            h("span.sm-dv-tree-chev" + (branch ? "" : ".is-leaf"), null, branch ? icon("chevR", "xs") : null),
            h("code.sm-dv-tree-name", null, String(entry.name)),
            kind ? h("span.sm-dv-tree-kind", null, kind) : null,
            size ? h("span.sm-dv-tree-size", null, size) : null,
            value,
            entry.made_by ? h("span.sm-dv-made", null, icon("history", "xs"), entry.made_by) : null);
            return h("div.sm-dv-tree-node", null, toggle, kids);
        }

        async function readUns(path) {
            const a = await call("POST", "/api/notebooks/" + encodeURIComponent(ws.view.notebook.id) + "/dataview/table",
                { data: state.dataId, block: "uns", path, start: 0, stop: 200 });
            const w = (a.window && a.window.window) || a.window || {};
            return w.children !== undefined ? w : w.tree || w;
        }

        // -- the not-available state: the columns, as far as the notebook knows them --

        function columnList(columns) {
            const list = h("div.sm-dv-cols", { role: "table", "aria-label": "obs columns" },
                h("div.sm-dv-cols-row.is-head", { role: "row" }, h("span", null, "Column"), h("span", null, "Kind"), h("span", null, "Values")));
            columns.forEach((c) => list.append(h("div.sm-dv-cols-row", { role: "row" },
                h("code", { title: c.name }, c.name, c.role ? h("span.sm-tbl-role", null, c.role) : null),
                h("span", null, c.kind === "number" ? "Numbers" : c.kind === "id" ? "Names (many)" : "Groups"),
                h("span.sm-muted", null, c.n_categories ? exact(c.n_categories) + (c.n_categories === 1 ? " group" : " groups") : "—"))));
            return h("div.sm-dv-colsbox", null, h("h3", null, "Columns of obs"), list);
        }

        function nameList(names) {
            return h("div.sm-dv-colsbox", null, h("h3", null, "Marker names"),
                h("div.sm-dv-names", null, names.map((m) => h("code", null, m))));
        }

        current = { close, switchTo, show, get dataId() { return state.dataId; } };
        paintSwitch();
        show(o.tab || was.tab || "overview");
        return current;
    }

    return { open, restore, normalize, fromWorking, get current() { return current; } };
})();
