// SCIMAP notebook: the variable browser of the Subsets sheet (scimapSubsetSheet.js).
//
// What a filter can read, laid out over the tree's stage instead of in a dropdown: a large search
// field, chips that narrow it to one kind (cell types and clusters, ROIs, markers, gates, numbers,
// metadata, the map) with how many each holds, and tiles in a grid. A category's tile shows its
// most frequent values within the parent subset; a marker's or a number's, its histogram there --
// fetched only for the tiles in view, a batch at a time (subsets/profile), so a panel of thousands
// of genes costs what is on screen. Type to narrow, arrows to move, Enter to pick.
//
// The same panel chooses which markers a subset keeps (mode "markers"): tiles toggle, All / None,
// and Done.
//
// ScimapSubsetBrowser.open(host, options) -> { close() }
//   options: { mode: "variable" | "markers", fields, gated, parentName, profile(variables) -> Promise<[summary]>,
//              onPick(variable), selected: [markers] | null, onMarkers(list | null), onClose() }
window.ScimapSubsetBrowser = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const RECENT = "scimap.subsetBrowser.recent.v1";
    const SVG = "http://www.w3.org/2000/svg";
    const MARKER_CAP = 400;   // tiles drawn before the search narrows a huge panel

    function recent() {
        try { return JSON.parse(localStorage.getItem(RECENT) || "[]"); } catch (err) { return []; }
    }
    function remember(variable) {
        try {
            const key = JSON.stringify(variable);
            const list = [key, ...recent().filter((k) => k !== key)].slice(0, 8);
            localStorage.setItem(RECENT, JSON.stringify(list));
        } catch (err) { /* private window: nothing kept */ }
    }

    const ROLE = { labels: "types", clusters: "types", same: "types", neighborhoods: "types", regions: "rois",
        samples: "meta", flags: "meta" };
    const KINDS = [
        ["types", "Cell types and clusters"], ["rois", "ROIs"], ["markers", "Markers"], ["gates", "Gates"],
        ["numbers", "Measurements"], ["meta", "Metadata"], ["map", "Map"],
    ];

    /** Every variable the fields offer, as tiles: {key, kind, label, hint, variable, column}. */
    function catalogue(fields, gated, layer) {
        const out = [];
        const skip = new Set([fields.x_column, fields.y_column].filter(Boolean));
        // `source_row` is a subset's way back to its source's rows, not something to filter on.
        (fields.columns || []).filter((c) => c.name !== "source_row").forEach((c) => {
            const kind = c.kind === "category" ? (ROLE[c.role] || "meta") : c.kind === "number" ? "numbers" : "meta";
            out.push({ key: "obs:" + c.name, kind, label: c.name, column: c,
                hint: c.kind === "category" ? (c.n ? c.n + " values" : "") : c.kind === "number" ? (skip.has(c.name) ? "position" : "number") : "text",
                variable: { type: "obs", name: c.name }, profile: c.kind === "number" || c.kind === "category" ? { obs: c.name } : null });
        });
        (fields.markers || []).forEach((m) => out.push({ key: "marker:" + (layer || "X") + ":" + m, kind: "markers", label: m,
            variable: { type: "marker", name: m, layer: layer && layer !== "X" ? layer : null },
            profile: Object.assign({ marker: m }, layer && layer !== "X" ? { layer } : {}) }));
        if (fields.gated) {
            (fields.markers || []).filter((m) => !(fields.stains || []).includes(m)).forEach((m) => out.push({
                key: "gate:" + m, kind: "gates", label: m, hint: "positive or negative",
                variable: { type: "gate", name: m }, profile: { marker: m, layer: fields.gated }, gate: true }));
        }
        out.push({ key: "map", kind: "map", label: "A shape on the tissue", hint: "Draw it with the lasso", variable: { type: "polygon" } });
        return out;
    }

    function spark(summary, gate) {
        const svg = document.createElementNS(SVG, "svg");
        svg.setAttribute("class", "sbb-spark");
        svg.setAttribute("viewBox", "0 0 100 24");
        svg.setAttribute("preserveAspectRatio", "none");
        if (!summary || summary.kind !== "number" || !summary.kept || !summary.kept.length) return svg;
        const n = summary.kept.length;
        const peak = Math.max(1, ...summary.kept);
        const edges = summary.edges || [];
        for (let i = 0; i < n; i += 1) {
            const r = document.createElementNS(SVG, "rect");
            const hh = Math.max(summary.kept[i] ? 1 : 0, Math.sqrt(summary.kept[i] / peak) * 23);
            r.setAttribute("x", (i * 100) / n + 0.4);
            r.setAttribute("width", Math.max(0.4, 100 / n - 0.8));
            r.setAttribute("y", 24 - hh);
            r.setAttribute("height", hh);
            const mid = edges.length ? (edges[i] + edges[i + 1]) / 2 : 0;
            r.setAttribute("class", gate && mid >= 0.5 ? "is-pos" : "");
            svg.append(r);
        }
        return svg;
    }

    function share(summary) {
        if (!summary || summary.kind !== "number" || !summary.edges) return null;
        let pos = 0, all = 0;
        summary.kept.forEach((v, i) => { all += v; if ((summary.edges[i] + summary.edges[i + 1]) / 2 >= 0.5) pos += v; });
        return all ? pos / all : null;
    }

    function open(host, options) {
        const o = options || {};
        const fields = o.fields || { columns: [], markers: [], layers: [] };
        const markersMode = o.mode === "markers";
        const layers = ["X", ...(fields.layers || []).filter((l) => l !== fields.gated && l !== "X")];
        let layer = layers.includes("log") ? "log" : "X";
        let kind = markersMode ? "markers" : "all";
        let query = "";
        let items = [];
        const profiles = new Map();
        const wanted = new Set();
        let timer = 0;
        const picked = new Set(markersMode ? (o.selected || fields.markers || []) : []);

        const search = h("input.sbb-search", { type: "search", spellcheck: "false", autocomplete: "off",
            placeholder: markersMode ? "Find a marker" : "Find a column, marker, gate or ROI",
            oninput: () => {
                query = search.value.trim().toLowerCase();
                // A search looks everywhere when the chosen kind holds no match.
                if (query && kind !== "all" && !markersMode && !items.some((it) => it.kind === kind && matches(it))) kind = "all";
                paint();
            },
            onkeydown: (e) => {
                if (e.key === "ArrowDown") { e.preventDefault(); focusTile(0); }
                if (e.key === "Enter") { const first = grid.querySelector(".sbb-tile"); if (first) first.click(); }
            } });
        const chips = h("div.sbb-chips", { role: "tablist" });
        const grid = h("div.sbb-body");
        const foot = h("footer.sbb-foot");
        const close = h("button.sbb-x", { type: "button", "aria-label": "Close", onclick: () => shut() }, icon("x", "sm"));
        const panel = h("section.sbb" + (markersMode ? ".is-markers" : ""), { role: "dialog", "aria-label": markersMode ? "Markers to keep" : "Add a condition" },
            h("header.sbb-head", null,
                h("div.sbb-title", null, h("strong", null, markersMode ? "Markers to keep" : "Add a condition"),
                    h("span", null, o.parentName ? (markersMode ? "of those " + o.parentName + " keeps" : "counts within " + o.parentName) : "")),
                close),
            h("div.sbb-searchrow", null, icon("search", "sm"), search),
            chips, grid, markersMode ? foot : null);
        const scrim = h("div.sbb-scrim", { onclick: () => shut() });
        host.append(scrim, panel);
        requestAnimationFrame(() => search.focus());

        const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
            entries.forEach((e) => { if (e.isIntersecting && e.target._item && e.target._item.profile) { wanted.add(e.target._item); } });
            if (wanted.size) { clearTimeout(timer); timer = setTimeout(load, 90); }
        }, { root: grid, rootMargin: "120px" }) : null;

        async function load() {
            const batch = [...wanted].filter((it) => !profiles.has(it.key)).slice(0, 48);
            wanted.clear();
            if (!batch.length || !o.profile) return;
            batch.forEach((it) => profiles.set(it.key, null));
            let answer = [];
            try { answer = await o.profile(batch.map((it) => it.profile)); } catch (err) { answer = []; }
            batch.forEach((it, i) => profiles.set(it.key, answer[i] || false));
            batch.forEach((it) => { const tile = grid.querySelector(`[data-key="${CSS.escape(it.key)}"]`); if (tile) fill(tile, it); });
        }

        function matches(it) {
            if (!query) return true;
            const text = (it.label + " " + (it.hint || "") + " " + ((it.column && it.column.categories) || []).slice(0, 40).join(" ")).toLowerCase();
            return query.split(/\s+/).every((q) => text.includes(q));
        }

        function paintChips() {
            chips.textContent = "";
            if (markersMode) {
                if (layers.length > 1) {
                    chips.append(h("span.sbb-chiplabel", null, "Values from"), ...layers.map((l) => h("button.sbb-chip" + (l === layer ? ".is-on" : ""), {
                        type: "button", onclick: () => { layer = l; build(); paint(); } }, l)));
                }
                return;
            }
            const counts = {};
            items.filter(matches).forEach((it) => { counts[it.kind] = (counts[it.kind] || 0) + 1; });
            const total = Object.values(counts).reduce((a, b) => a + b, 0);
            chips.append(h("button.sbb-chip" + (kind === "all" ? ".is-on" : ""), { type: "button", role: "tab", onclick: () => { kind = "all"; paint(); } },
                "All", h("span", null, String(total))));
            KINDS.filter(([k]) => counts[k]).forEach(([k, label]) => chips.append(h("button.sbb-chip" + (kind === k ? ".is-on" : ""),
                { type: "button", role: "tab", onclick: () => { kind = k; paint(); } }, label, h("span", null, String(counts[k])))));
            if (layers.length > 1 && (kind === "markers" || kind === "all")) {
                chips.append(h("span.sbb-grow"), h("span.sbb-chiplabel", null, "Marker values"),
                    ...layers.map((l) => h("button.sbb-chip.is-small" + (l === layer ? ".is-on" : ""), {
                        type: "button", onclick: () => { layer = l; build(); paint(); } }, l)));
            }
        }

        function tile(it) {
            const on = markersMode && picked.has(it.label);
            const node = h("button.sbb-tile.is-" + it.kind + (on ? ".is-on" : ""), {
                type: "button", "data-key": it.key, role: markersMode ? "checkbox" : "option",
                "aria-checked": markersMode ? (on ? "true" : "false") : null,
                onclick: () => {
                    if (markersMode) {
                        if (picked.has(it.label)) picked.delete(it.label); else picked.add(it.label);
                        node.classList.toggle("is-on", picked.has(it.label));
                        node.setAttribute("aria-checked", picked.has(it.label) ? "true" : "false");
                        paintFoot();
                        return;
                    }
                    remember(it.variable);
                    shut();
                    o.onPick(it.variable);
                },
                onkeydown: (e) => arrows(e, node) },
            h("span.sbb-tname", null, markersMode ? h("i.sbb-check", null, icon("check", "xs")) : null, h("span", null, it.label)),
            h("span.sbb-tsub", null, it.hint || ""),
            h("span.sbb-tviz"));
            node._item = it;
            fill(node, it);
            if (observer && it.profile && !profiles.has(it.key)) observer.observe(node);
            return node;
        }

        function fill(node, it) {
            const viz = node.querySelector(".sbb-tviz");
            const sub = node.querySelector(".sbb-tsub");
            const p = profiles.get(it.key);
            viz.textContent = "";
            if (it.kind === "map") { viz.append(icon("lasso", "sm")); return; }
            if (p === undefined || p === null) { viz.classList.add("is-wait"); return; }
            viz.classList.remove("is-wait");
            if (!p) return;
            if (p.kind === "category") {
                const total = Math.max(1, p.values.reduce((a, v) => a + v.kept, 0));
                const colors = (it.column && it.column.colors) || {};
                const bar = h("span.sbb-stack");
                p.values.slice(0, 8).forEach((v, i) => bar.append(h("i", { style: { width: (100 * v.kept / total) + "%",
                    background: colors[v.value] || `hsl(205 ${30 + i * 6}% ${38 + i * 7}%)` } })));
                viz.append(bar);
                sub.textContent = p.values.slice(0, 3).map((v) => v.value).join(", ") + (p.values.length > 3 ? "…" : "");
            } else {
                viz.append(spark(p, it.gate));
                if (it.gate) {
                    const s = share(p);
                    if (s !== null) sub.textContent = Math.round(s * 100) + "% positive";
                }
            }
        }

        function arrows(e, node) {
            const tiles = [...grid.querySelectorAll(".sbb-tile")];
            const i = tiles.indexOf(node);
            if (i < 0) return;
            const per = Math.max(1, Math.round(grid.clientWidth / (node.offsetWidth + 8)));
            const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: per, ArrowUp: -per }[e.key];
            if (step === undefined) return;
            e.preventDefault();
            if (i + step < 0) { search.focus(); return; }
            focusTile(Math.min(tiles.length - 1, i + step));
        }
        function focusTile(i) { const t = grid.querySelectorAll(".sbb-tile")[i]; if (t) t.focus(); }

        function paint() {
            paintChips();
            if (observer) observer.disconnect();
            grid.textContent = "";
            const shown = items.filter((it) => (kind === "all" || it.kind === kind) && matches(it));
            if (!markersMode && !query && kind === "all") {
                const keys = recent();
                const used = keys.map((k) => items.find((it) => JSON.stringify(it.variable) === k)).filter(Boolean).slice(0, 6);
                if (used.length) grid.append(section("Recent", used, "is-recent"));
            }
            KINDS.forEach(([k, label]) => {
                const list = shown.filter((it) => it.kind === k);
                if (!list.length) return;
                const capped = (k === "markers" || k === "gates") && list.length > MARKER_CAP ? list.slice(0, MARKER_CAP) : list;
                grid.append(section(markersMode ? "" : label, capped, "is-" + k,
                    capped.length < list.length ? `${list.length - capped.length} more: type to find them` : ""));
            });
            if (!grid.children.length) grid.append(h("div.sbb-empty", null, icon("search", "sm"), h("span", null, "Nothing matches “" + query + "”.")));
            paintFoot();
        }

        function section(title, list, cls, more) {
            return h("div.sbb-section." + cls, null,
                title ? h("div.sbb-shead", null, title, h("span", null, String(list.length))) : null,
                h("div.sbb-grid", null, ...list.map(tile)),
                more ? h("div.sbb-more", null, more) : null);
        }

        function paintFoot() {
            if (!markersMode) return;
            const total = (fields.markers || []).length;
            foot.textContent = "";
            const put = (...kids) => foot.append(...kids.filter(Boolean));
            put(h("span.sbb-count", null, picked.size + " of " + total + " markers"),
                h("button.sbb-link", { type: "button", onclick: () => { (fields.markers || []).forEach((m) => picked.add(m)); paint(); } }, "All"),
                h("button.sbb-link", { type: "button", onclick: () => { picked.clear(); paint(); } }, "None"),
                query ? h("button.sbb-link", { type: "button", onclick: () => {
                    items.filter(matches).forEach((it) => picked.add(it.label)); paint(); } }, "Add these") : null,
                h("span.sbb-grow"),
                h("button.sbb-btn", { type: "button", onclick: () => shut() }, "Cancel"),
                h("button.sbb-btn.is-primary", { type: "button", disabled: picked.size ? null : true, onclick: () => {
                    const all = picked.size === total;
                    const list = (fields.markers || []).filter((m) => picked.has(m));
                    shut();
                    o.onMarkers(all ? null : list);
                } }, "Done"));
        }

        let closed = false;
        function shut() {
            if (closed) return;
            closed = true;
            if (observer) observer.disconnect();
            clearTimeout(timer);
            const out = panel.animate && !matchMedia("(prefers-reduced-motion: reduce)").matches
                ? panel.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(6px) scale(.99)" }], { duration: 140, easing: "cubic-bezier(.4,0,1,1)" })
                : null;
            let gone = false;
            const done = () => { if (gone) return; gone = true; panel.remove(); scrim.remove(); if (o.onClose) o.onClose(); };
            if (out) { out.onfinish = done; setTimeout(done, 200); } else done();
        }

        function build() {
            items = catalogue(fields, o.gated, layer);
            if (markersMode) items = items.filter((it) => it.kind === "markers");
        }
        build();
        paint();
        return { close: shut, el: panel };
    }

    return { open, __test: { catalogue } };
})();
