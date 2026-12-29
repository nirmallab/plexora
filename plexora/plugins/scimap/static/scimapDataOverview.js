// View data > Overview: what the data holds and what has been done to it, at a glance.
//
// One quiet page, no chart for its own sake: a line of the four counts that
// size the data (cells, images, markers, metadata columns) and the file's
// size; cells per image as bars; the value layers and where positions come
// from; the label columns by what made them (phenotypes, clusters,
// neighborhoods, ROIs, samples), each a strip of its notebook colours that
// opens to its groups and their counts; the saved subsets; and the steps that
// have results. Everything comes from what the notebook already holds
// (`ws.view`) and from read-only dataview routes; a subset's own counts are
// read when it is the data shown.
//
// Public: ScimapDataOverview.mount(host, shared) -> {destroy}
window.ScimapDataOverview = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const fmt = (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : window.ScimapDom.n(v));
    const exact = (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : window.ScimapDom.n(v));

    //: Label columns grouped by what made them (tools.column_roles), in reading order.
    const ROLE_GROUPS = [
        { role: "labels", title: "Phenotypes" },
        { role: "clusters", title: "Clusters" },
        { role: "neighborhoods", title: "Neighborhoods" },
        { role: "regions", title: "ROIs" },
        { role: "samples", title: "Samples" },
        { role: "flags", title: "Quality flags" },
    ];
    const IMAGE_ROWS = 10;

    function bytes(n) {
        if (!(n > 0)) return null;
        const units = ["B", "KB", "MB", "GB", "TB"];
        let i = 0;
        let v = n;
        while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
        return (v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1)) + " " + units[i];
    }

    function mount(host, shared) {
        const ws = shared.ws;
        const root = h("div.sm-dvo");
        host.append(root);
        let seq = 0;
        let alive = true;
        const off = shared.on((what) => { if (what === "data") paint(); });

        async function paint() {
            const mine = ++seq;
            const dataId = shared.dataId;
            const working = shared.working || {};
            const entry = shared.entryOf(dataId) || {};
            const main = dataId === "main";
            root.innerHTML = "";
            root.append(h("div.sm-dv-loading", null, h("span.sm-spin"), "Reading what the data holds…"));
            // The structure says the columns, layers and embeddings of this data object (a subset has its own).
            let structure = null, labels = null, roles = ws.view.roles || {}, held = null;
            try {
                const a = await shared.about(dataId);
                structure = window.ScimapData.normalize(a.structure, working);
                labels = a.labels || null;
                if (a.roles && Object.keys(a.roles).length) roles = a.roles;
                held = a.image_counts || null;
            } catch (_) {
                structure = window.ScimapData.fromWorking(working, entry);
            }
            let counts = held || (main ? working.image_counts || null : null);
            if (!counts && working.image_column) {
                try {
                    const a = await shared.call("GET", "/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/column?data=" +
                        encodeURIComponent(dataId) + "&name=" + encodeURIComponent(working.image_column));
                    counts = Object.fromEntries(((a.column || {}).top || []).map((t) => [t.value, t.count]));
                } catch (_) { counts = null; }
            }
            if (mine !== seq || !alive) return;
            root.innerHTML = "";
            const nCells = entry.n_cells !== undefined && entry.n_cells !== null ? entry.n_cells : structure.obs.n;
            const images = counts ? Object.keys(counts) : working.images || [];
            const vName = /^st-/.test(String((ws.view.data_type || {}).mode || "")) || (ws.view.data_type || {}).raw_counts ? "genes" : "markers";
            const meta = structure.obs.columns.filter((c) => ![working.x_column, working.y_column, working.cell_column].includes(c.name));
            root.append(facts([
                [nCells, "cells"],
                [images.length || 1, images.length === 1 ? "image" : "images"],
                [structure.var.n, vName],
                [meta.length, "metadata columns"],
            ], main ? bytes(working.size) : null, entry));
            // One image: its count is in the line above, so the values take the row.
            const grid = h("div.sm-dvo-grid" + (images.length > 1 ? "" : ".is-one"));
            if (images.length > 1) grid.append(imageBars(counts, nCells));
            grid.append(valuesCard(structure, working));
            root.append(grid);
            root.append(annotations(structure, working, labels, roles));
            const subs = subsetsCard(nCells);
            if (subs) root.append(subs);
            root.append(resultsCard());
        }

        function facts(list, size, entry) {
            return h("section.sm-dvo-facts", null,
                h("div.sm-dvo-name", null, h("span.sm-dvo-kicker", null, ((ws.view.notebook.context || {}).name || "Data")
                    + (entry.id && entry.id !== "main" ? " · subset" : "")),
                h("strong", null, entry.name || "All cells")),
                h("div.sm-dvo-nums", null, list.map(([n, word]) => h("div.sm-dvo-num", null,
                    h("strong", { title: exact(n) }, fmt(n)), h("span", null, word))),
                size ? h("div.sm-dvo-num.is-size", null, h("strong", null, size), h("span", null, "on disk")) : null));
        }

        function card(title, sub, body, cls) {
            return h("section.sm-dvo-card" + (cls ? "." + cls : ""), null,
                h("header.sm-dvo-card-head", null, h("h3", null, title), sub ? h("span.sm-dvo-card-sub", null, sub) : null), body);
        }

        function imageBars(counts, nCells) {
            const rows = Object.entries(counts || {}).sort((a, b) => b[1] - a[1]);
            if (!rows.length) return card("Cells per image", null, h("p.sm-dvo-empty", null, "One image."));
            const top = rows[0][1] || 1;
            const list = h("div.sm-dvo-bars");
            const draw = (all) => {
                list.innerHTML = "";
                (all ? rows : rows.slice(0, IMAGE_ROWS)).forEach(([name, n]) => {
                    const bar = h("span.sm-dvo-bar-fill");
                    bar.style.width = Math.max(1.5, (n / top) * 100) + "%";
                    list.append(h("div.sm-dvo-bar", { title: name + ": " + exact(n) + " cells" },
                        h("span.sm-dvo-bar-name", null, name), h("span.sm-dvo-bar-track", null, bar),
                        h("span.sm-dvo-bar-n", null, fmt(n)),
                        h("span.sm-dvo-bar-p", null, nCells ? ((n / nCells) * 100).toFixed(n / nCells < 0.1 ? 1 : 0) + "%" : "")));
                });
                if (!all && rows.length > IMAGE_ROWS) {
                    list.append(h("button.sm-dvo-more", { type: "button", onclick: () => draw(true) },
                        "Show all " + rows.length + " images"));
                }
                // A cohort's hundreds of images scroll in their own box.
                list.classList.toggle("is-long", Boolean(all) && rows.length > 30);
            };
            draw(false);
            const ns = rows.map((r) => r[1]);
            const sub = rows.length > 1 ? fmt(Math.min(...ns)) + " to " + fmt(Math.max(...ns)) + " per image" : null;
            return card("Cells per image", sub, list);
        }

        function valuesCard(s, working) {
            const layers = [{ name: "X", note: working.x_logged ? "log-transformed" : "as stored" }]
                .concat(s.raw ? [{ name: "raw", note: "as read" }] : [])
                .concat((s.layers || []).map((l) => ({ name: l.name, note: l.made_by ? "from " + l.made_by : null })));
            const pos = [];
            if (working.x_column && working.y_column) pos.push(working.x_column + ", " + working.y_column);
            // A step's own table with a row per cell (celltypes_states) is kept in obsm too; it places no cell.
            const places = (m) => /^(X_|spatial)/.test(m.name);
            const named = (m) => m.name + (m.made_by ? " (" + m.made_by + ")" : "");
            (s.obsm || []).filter(places).forEach((m) => pos.push(named(m)));
            const tables = (s.obsm || []).filter((m) => !places(m)).map(named);
            const unit = working.coordinate_unit || (working.spatial_scale ? "µm" : null);
            return card("Values and positions", null, h("div.sm-dvo-kv", null,
                h("div.sm-dvo-kv-row", null, h("span.sm-dvo-k", null, "Expression layers"),
                    h("span.sm-dvo-chips", null, layers.map((l) => h("span.sm-dvo-chip", { "data-tooltip": l.note || null },
                        h("code", null, l.name), l.note ? h("span.sm-muted", null, l.note) : null)))),
                h("div.sm-dvo-kv-row", null, h("span.sm-dvo-k", null, "Positions and embeddings"),
                    pos.length ? h("span.sm-dvo-chips", null, pos.map((p) => h("span.sm-dvo-chip", null, h("code", null, p))))
                        : h("span.sm-muted", null, "None")),
                tables.length ? h("div.sm-dvo-kv-row", null, h("span.sm-dvo-k", null, "Tables per cell"),
                    h("span.sm-dvo-chips", null, tables.map((p) => h("span.sm-dvo-chip", null, h("code", null, p))))) : null,
                unit ? h("div.sm-dvo-kv-row", null, h("span.sm-dvo-k", null, "Coordinate unit"), h("span", null, unit)) : null,
                h("div.sm-dvo-kv-row", null, h("span.sm-dvo-k", null, "Shape"),
                    h("span", null, exact(s.obs.n) + " × " + exact(s.var.n) + (s.X.sparse ? " · sparse" : "")))));
        }

        /** The label columns, grouped by what made them; each opens to its groups. */
        function annotations(s, working, labels, roles) {
            // This data's own columns; All cells' stand in until the server has said.
            const byName = labels ? new Map(Object.entries(labels)) : new Map((working.columns || []).map((c) => [c.name, c]));
            const made = new Map((s.obs.columns || []).map((c) => [c.name, c.made_by]));
            const cats = (s.obs.columns || []).filter((c) => (byName.get(c.name) || c).kind === "category" && c.name !== working.image_column);
            const groups = ROLE_GROUPS.map((g) => ({ ...g, cols: cats.filter((c) => roles[c.name] === g.role) }));
            const known = new Set(groups.flatMap((g) => g.cols.map((c) => c.name)));
            const other = cats.filter((c) => !known.has(c.name));
            if (other.length) groups.push({ role: "other", title: "Other groups", cols: other });
            const body = h("div.sm-dvo-annot");
            groups.filter((g) => g.cols.length).forEach((g) => {
                const rows = () => h("div.sm-dvo-annot-rows", null, g.cols.map((c) => annotRow(c.name, byName.get(c.name) || c, made.get(c.name))));
                // The steps' own working columns, many and by their stored names: folded, the labels one reads stay in view.
                body.append(h("div.sm-dvo-annot-group", null, h("span.sm-dvo-annot-title", null, g.title),
                    (g.role === "flags" || g.role === "other") && g.cols.length > 3 ? window.ScimapKit.fold({ label: g.cols.length + " columns", content: rows }).node : rows()));
            });
            if (!body.childNodes.length) body.append(h("p.sm-dvo-empty", null, "No label columns yet: phenotypes, clusters and ROIs appear here once a step makes them."));
            return card("Annotations", cats.length ? cats.length + (cats.length === 1 ? " column" : " columns") : null, body, "is-wide");
        }

        function annotRow(name, col, madeBy) {
            const categories = col.categories || [];
            const colors = col.colors || {};
            const strip = h("span.sm-dvo-strip");
            categories.slice(0, 24).forEach((c) => {
                const sw = h("span.sm-dvo-sw", { title: c });
                sw.style.background = colors[c] || "var(--sm-rule)";
                strip.append(sw);
            });
            const nGroups = col.n || col.n_categories || categories.length;
            const kids = h("div.sm-dvo-cats", { hidden: true });
            let loaded = false;
            const row = h("button.sm-dvo-annot-row", { type: "button", "aria-expanded": "false",
                onclick: async () => {
                    const open = row.getAttribute("aria-expanded") !== "true";
                    row.setAttribute("aria-expanded", String(open));
                    kids.hidden = !open;
                    if (!open || loaded) return;
                    loaded = true;
                    kids.append(h("div.sm-dv-loading", null, h("span.sm-spin"), "Counting…"));
                    try {
                        const a = await shared.call("GET", "/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/column?data=" +
                            encodeURIComponent(shared.dataId) + "&name=" + encodeURIComponent(name));
                        const summary = a.column || {};
                        kids.innerHTML = "";
                        (summary.top || []).forEach((t) => {
                            const sw = h("span.sm-dvo-sw");
                            sw.style.background = colors[t.value] || "var(--sm-rule)";
                            kids.append(h("span.sm-dvo-cat", { title: t.value + ": " + exact(t.count) + " cells" }, sw,
                                h("span.sm-dvo-cat-name", null, t.value), h("span.sm-dvo-cat-n", null, fmt(t.count))));
                        });
                        if ((summary.groups || 0) > (summary.top || []).length) {
                            kids.append(h("span.sm-dvo-cat.is-more", null, "and " + (summary.groups - summary.top.length) + " more"));
                        }
                    } catch (err) {
                        kids.innerHTML = "";
                        kids.append(h("span.sm-dvo-empty", null, err.message));
                    }
                } },
            h("span.sm-dvo-annot-chev", null, icon("chevR", "xs")),
            h("code.sm-dvo-annot-name", null, name),
            h("span.sm-dvo-annot-n", null, nGroups + (nGroups === 1 ? " group" : " groups")),
            strip,
            madeBy ? h("span.sm-dvo-annot-made", null, icon("history", "xs"), madeBy) : h("span.sm-dvo-annot-made.sm-muted", null, "with the data"));
            return h("div.sm-dvo-annot-item", null, row, kids);
        }

        function subsetsCard(nAll) {
            const subs = (ws.view.data || []).filter((d) => d.id !== "main" && !d.missing);
            if (!subs.length) return null;
            const all = (shared.entryOf("main") || {}).n_cells || nAll;
            const list = h("div.sm-dvo-subs", null, subs.map((d) => h("button.sm-dvo-sub" + (d.id === shared.dataId ? ".is-on" : ""), { type: "button",
                "data-tooltip": d.id === shared.dataId ? "Shown now" : "Show this subset",
                onclick: () => { if (window.ScimapData && d.id !== shared.dataId) window.ScimapData.open(ws, { dataId: d.id }); } },
            icon("filter", "xs"), h("span.sm-dvo-sub-name", null, d.name),
            d.n_cells !== undefined && d.n_cells !== null ? h("span.sm-dvo-sub-n", null, fmt(d.n_cells) + (all ? " · " + ((d.n_cells / all) * 100).toFixed(d.n_cells / all < 0.1 ? 1 : 0) + "%" : "")) : null)));
            return card("Subsets", subs.length + (subs.length === 1 ? " saved" : " saved"), list, "is-wide");
        }

        function resultsCard() {
            const cells = (ws.view.notebook.cells || []).filter((c) => c.tool !== "prepare" && c.run && c.run.status === "done");
            const tools = ws.tools || {};
            const body = h("div.sm-dvo-results");
            cells.forEach((c, i) => {
                const t = tools[c.tool] || {};
                const eff = (c.run && c.run.effective) || {};
                body.append(h("button.sm-dvo-result", { type: "button", "data-tooltip": "Go to this step",
                    onclick: () => { shared.ws.focusCell && shared.ws.focusCell(c.id, true); } },
                h("span.sm-dvo-result-i", null, String(i + 1).padStart(2, "0")),
                window.ScimapIcons && t.icon ? icon(t.icon, "xs") : null,
                h("span.sm-dvo-result-name", null, t.name || c.tool),
                eff.label ? h("code.sm-dvo-result-col", null, eff.label) : null));
            });
            if (!cells.length) body.append(h("p.sm-dvo-empty", null, "No step has a result yet."));
            return card("Results", cells.length ? cells.length + (cells.length === 1 ? " step" : " steps") + " with results" : null, body, "is-wide");
        }

        paint();
        return { destroy() { alive = false; off(); root.remove(); } };
    }

    return { mount };
})();
