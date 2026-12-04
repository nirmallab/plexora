// SCIMAP notebook: choosing what a subset reads, in the Subsets sheet (scimapSubsetSheet.js).
//
// Add a condition, in two steps, in a panel beside the card (never a dropdown):
//   1. What to keep cells by: a short list of kinds -- a cell type or cluster, an ROI, a marker's
//      expression, a gate, a measurement, metadata, a shape on the map -- each with what it holds.
//   2. Which one: a compact list of that kind, in columns, each row with a small histogram or bar of
//      its values within the parent subset (fetched only for the rows in view). A search from step 1
//      looks through every kind at once.
//
// Markers to keep (adata.var), in the same panel: by name (search, tick, or paste a list), or by a
// column of adata.var (its values, or a range of a number), which ticks the markers it describes.
//
// ScimapSubsetBrowser.open(host, options) -> { close() }
//   options: { mode: "variable" | "markers", fields, gated, parentName, profile(variables) -> Promise<[summary]>,
//              onPick(variable), selected: [markers], onMarkers(list | null), onClose() }
window.ScimapSubsetBrowser = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const RECENT = "scimap.subsetBrowser.recent.v1";
    const SVG = "http://www.w3.org/2000/svg";

    function recent() {
        try { return JSON.parse(localStorage.getItem(RECENT) || "[]"); } catch (err) { return []; }
    }
    function remember(variable) {
        try {
            const key = JSON.stringify(variable);
            localStorage.setItem(RECENT, JSON.stringify([key, ...recent().filter((k) => k !== key)].slice(0, 6)));
        } catch (err) { /* private window: nothing kept */ }
    }

    const ROLE = { labels: "types", clusters: "types", same: "types", neighborhoods: "types", regions: "rois",
        samples: "meta", flags: "meta" };
    const KINDS = {
        types: { title: "Cell type or cluster", icon: "tag", say: "A label every cell carries" },
        rois: { title: "ROI", icon: "map", say: "Inside regions drawn on the tissue" },
        markers: { title: "Marker expression", icon: "chip", say: "High or low on a marker" },
        gates: { title: "Gate", icon: "sliders", say: "Positive or negative by its gate" },
        numbers: { title: "Measurement", icon: "bars", say: "A number each cell has" },
        meta: { title: "Sample or metadata", icon: "database", say: "Image, sample, batch and more" },
        map: { title: "A shape on the tissue", icon: "lasso", say: "Draw around cells on the map" },
    };
    const ORDER = ["types", "rois", "markers", "gates", "numbers", "meta", "map"];

    /** Every variable the fields offer: {key, kind, label, hint, variable, profile, column}. */
    function catalogue(fields, gated, layer) {
        const out = [];
        const skip = new Set([fields.x_column, fields.y_column].filter(Boolean));
        (fields.columns || []).filter((c) => c.name !== "source_row").forEach((c) => {
            const kind = c.kind === "category" ? (ROLE[c.role] || "meta") : c.kind === "number" ? "numbers" : "meta";
            out.push({ key: "obs:" + c.name, kind, label: c.name, column: c,
                hint: c.kind === "category" ? (c.n ? c.n + " values" : "") : skip.has(c.name) ? "position" : "",
                variable: { type: "obs", name: c.name }, profile: c.kind === "number" || c.kind === "category" ? { obs: c.name } : null });
        });
        (fields.markers || []).forEach((m) => out.push({ key: "marker:" + (layer || "X") + ":" + m, kind: "markers", label: m,
            variable: { type: "marker", name: m, layer: layer && layer !== "X" ? layer : null },
            profile: Object.assign({ marker: m }, layer && layer !== "X" ? { layer } : {}) }));
        if (fields.gated) {
            (fields.markers || []).filter((m) => !(fields.stains || []).includes(m)).forEach((m) => out.push({
                key: "gate:" + m, kind: "gates", label: m, variable: { type: "gate", name: m },
                profile: { marker: m, layer: fields.gated }, gate: true }));
        }
        out.push({ key: "map", kind: "map", label: "A shape on the tissue", variable: { type: "polygon" } });
        return out;
    }

    function spark(summary, gate) {
        const svg = document.createElementNS(SVG, "svg");
        svg.setAttribute("class", "sbb-spark");
        svg.setAttribute("viewBox", "0 0 64 14");
        svg.setAttribute("preserveAspectRatio", "none");
        if (!summary || summary.kind !== "number" || !summary.kept || !summary.kept.length) return svg;
        const n = summary.kept.length, peak = Math.max(1, ...summary.kept), edges = summary.edges || [];
        for (let i = 0; i < n; i += 1) {
            const r = document.createElementNS(SVG, "rect");
            const hh = summary.kept[i] ? Math.max(1, Math.sqrt(summary.kept[i] / peak) * 14) : 0;
            r.setAttribute("x", (i * 64) / n);
            r.setAttribute("width", Math.max(0.6, 64 / n - 0.6));
            r.setAttribute("y", 14 - hh);
            r.setAttribute("height", hh);
            if (gate && edges.length && (edges[i] + edges[i + 1]) / 2 >= 0.5) r.setAttribute("class", "is-pos");
            svg.append(r);
        }
        return svg;
    }

    function positive(summary) {
        if (!summary || summary.kind !== "number" || !summary.edges) return null;
        let pos = 0, all = 0;
        summary.kept.forEach((v, i) => { all += v; if ((summary.edges[i] + summary.edges[i + 1]) / 2 >= 0.5) pos += v; });
        return all ? pos / all : null;
    }

    const plural = (n, word) => n.toLocaleString() + " " + word + (n === 1 ? "" : "s");

    function open(host, options) {
        const o = options || {};
        const fields = o.fields || { columns: [], markers: [], layers: [] };
        const markersMode = o.mode === "markers";
        const layers = ["X", ...(fields.layers || []).filter((l) => l !== fields.gated && l !== "X")];
        let layer = layers.includes("log") ? "log" : "X";
        let items = catalogue(fields, o.gated, layer);
        const profiles = new Map();
        const wanted = new Set();
        let timer = 0;

        const body = h("div.sbb-body");
        const close = h("button.sbb-x", { type: "button", "aria-label": "Close", onclick: () => shut() }, icon("x", "sm"));
        const title = h("strong", null, markersMode ? "Markers to keep" : "Add a condition");
        const sub = h("span", null, markersMode ? "adata.var · of those " + (o.parentName || "its parent") + " keeps"
            : "Counts within " + (o.parentName || "All cells"));
        const panel = h("section.sbb" + (markersMode ? ".is-markers" : ""), { role: "dialog", "aria-label": markersMode ? "Markers to keep" : "Add a condition" },
            h("header.sbb-head", null, h("div.sbb-title", null, title, sub), close), body);
        const scrim = h("div.sbb-scrim", { onclick: () => shut() });
        host.append(scrim, panel);

        const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
            entries.forEach((e) => { if (e.isIntersecting && e.target._item && e.target._item.profile) wanted.add(e.target._item); });
            if (wanted.size) { clearTimeout(timer); timer = setTimeout(load, 80); }
        }, { root: body, rootMargin: "80px" }) : null;

        async function load() {
            const batch = [...wanted].filter((it) => !profiles.has(it.key)).slice(0, 48);
            wanted.clear();
            if (!batch.length || !o.profile) return;
            batch.forEach((it) => profiles.set(it.key, null));
            let answer = [];
            try { answer = await o.profile(batch.map((it) => it.profile)); } catch (err) { answer = []; }
            batch.forEach((it, i) => profiles.set(it.key, answer[i] || false));
            batch.forEach((it) => { const row = body.querySelector(`[data-key="${CSS.escape(it.key)}"]`); if (row) fill(row, it); });
        }

        function searchField(placeholder, onInput, onEnter) {
            const input = h("input.sbb-search", { type: "search", spellcheck: "false", autocomplete: "off", placeholder,
                oninput: () => onInput(input.value.trim().toLowerCase()),
                onkeydown: (e) => {
                    if (e.key === "Enter" && onEnter) { e.preventDefault(); onEnter(); }
                    if (e.key === "ArrowDown") { e.preventDefault(); const first = body.querySelector(".sbb-row, .sbb-kind"); if (first) first.focus(); }
                } });
            return { node: h("label.sbb-searchrow", null, icon("search", "sm"), input), input };
        }

        function matches(it, query) {
            if (!query) return true;
            const text = (it.label + " " + ((it.column && it.column.categories) || []).slice(0, 40).join(" ")).toLowerCase();
            return query.split(/\s+/).every((q) => text.includes(q));
        }

        // -- step 1: what to keep cells by -------------------------------------------------------------

        function stepKinds() {
            if (observer) observer.disconnect();
            body.textContent = "";
            const counts = {};
            items.forEach((it) => { counts[it.kind] = (counts[it.kind] || 0) + 1; });
            const search = searchField("Search every column and marker", (q) => { if (q) stepList(null, q); }, null);
            body.append(search.node);
            const used = recent().map((k) => items.find((it) => JSON.stringify(it.variable) === k)).filter(Boolean).slice(0, 5);
            if (used.length) {
                body.append(h("div.sbb-recent", null, h("span", null, "Recent"),
                    ...used.map((it) => h("button.sbb-pill", { type: "button", onclick: () => pick(it) }, it.label))));
            }
            const list = h("div.sbb-kinds", { role: "list" });
            ORDER.filter((k) => counts[k]).forEach((k) => {
                const meta = KINDS[k];
                const n = counts[k];
                const examples = items.filter((it) => it.kind === k).slice(0, 3).map((it) => it.label);
                list.append(h("button.sbb-kind", { type: "button", role: "listitem",
                    onclick: () => (k === "map" ? pick(items.find((it) => it.kind === "map")) : stepList(k, "")),
                    onkeydown: (e) => arrows(e, ".sbb-kind") },
                h("span.sbb-kind-icon", null, icon(meta.icon, "sm")),
                h("span.sbb-kind-text", null, h("strong", null, meta.title),
                    h("span", null, k === "map" ? meta.say : examples.join(", ") + (n > 3 ? " and " + (n - 3).toLocaleString() + " more" : ""))),
                k === "map" ? h("span.sbb-kind-count") : h("span.sbb-kind-count", null, n.toLocaleString()),
                icon("chevR", "xs")));
            });
            body.append(list);
            requestAnimationFrame(() => search.input.focus());
        }

        // -- step 2: which one ----------------------------------------------------------------------------

        function stepList(kind, query) {
            if (observer) observer.disconnect();
            body.textContent = "";
            let q = query || "";
            const head = h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back", onclick: () => stepKinds() }, icon("chevL", "sm")),
                h("strong", null, kind ? KINDS[kind].title : "Everything"));
            if (kind === "markers" && layers.length > 1) {
                head.append(h("span.sbb-grow"), h("span.sbb-label", null, "Values"), ...layers.map((l) => h("button.sbb-seg" + (l === layer ? ".is-on" : ""), {
                    type: "button", onclick: () => { layer = l; items = catalogue(fields, o.gated, layer); stepList(kind, q); } }, l)));
            }
            const list = h("div.sbb-list");
            const search = searchField(kind ? "Find a " + KINDS[kind].title.toLowerCase() : "Search every column and marker",
                (value) => { q = value; paintRows(); },
                () => { const first = list.querySelector(".sbb-row"); if (first) first.click(); });
            search.input.value = q;
            search.input.addEventListener("keydown", (e) => { if (e.key === "Backspace" && !search.input.value) stepKinds(); });
            body.append(head, search.node, list);

            function paintRows() {
                if (observer) observer.disconnect();
                list.textContent = "";
                const shown = items.filter((it) => (kind ? it.kind === kind : it.kind !== "map") && matches(it, q));
                if (!shown.length) { list.append(h("div.sbb-empty", null, "Nothing matches “" + q + "”.")); return; }
                const groups = kind ? [[kind, shown]] : ORDER.map((k) => [k, shown.filter((it) => it.kind === k)]).filter(([, l]) => l.length);
                groups.forEach(([k, rows]) => {
                    if (!kind) list.append(h("div.sbb-group", null, KINDS[k].title, h("span", null, String(rows.length))));
                    const grid = h("div.sbb-rows" + (k === "markers" || k === "gates" ? ".is-dense" : ""));
                    rows.slice(0, 600).forEach((it) => grid.append(row(it)));
                    list.append(grid);
                    if (rows.length > 600) list.append(h("div.sbb-more", null, (rows.length - 600).toLocaleString() + " more: type to narrow"));
                });
            }
            paintRows();
            requestAnimationFrame(() => search.input.focus());
        }

        function row(it) {
            const node = h("button.sbb-row", { type: "button", "data-key": it.key, onclick: () => pick(it),
                onkeydown: (e) => arrows(e, ".sbb-row") },
            h("span.sbb-rname", null, it.label), h("span.sbb-rsub", null, it.hint || ""), h("span.sbb-rviz"));
            node._item = it;
            fill(node, it);
            if (observer && it.profile && !profiles.has(it.key)) observer.observe(node);
            return node;
        }

        function fill(node, it) {
            const viz = node.querySelector(".sbb-rviz");
            const sub = node.querySelector(".sbb-rsub");
            const p = profiles.get(it.key);
            viz.textContent = "";
            viz.classList.toggle("is-wait", Boolean(it.profile) && (p === undefined || p === null));
            if (!p) return;
            if (p.kind === "category") {
                const total = Math.max(1, p.values.reduce((a, v) => a + v.kept, 0));
                const colors = (it.column && it.column.colors) || {};
                const bar = h("span.sbb-stack");
                p.values.slice(0, 6).forEach((v, i) => bar.append(h("i", { style: { width: (100 * v.kept / total) + "%",
                    background: colors[v.value] || `hsl(205 ${24 + i * 8}% ${40 + i * 8}%)` } })));
                viz.append(bar);
                if (!sub.textContent) sub.textContent = p.values.length + " values";
            } else {
                viz.append(spark(p, it.gate));
                if (it.gate) { const s = positive(p); if (s !== null) sub.textContent = Math.round(s * 100) + "% +"; }
            }
        }

        function arrows(e, selector) {
            const all = [...body.querySelectorAll(selector)];
            const i = all.indexOf(e.currentTarget);
            if (i < 0) return;
            const per = selector === ".sbb-row" ? Math.max(1, Math.round(e.currentTarget.parentElement.clientWidth / Math.max(1, e.currentTarget.offsetWidth))) : 1;
            const step = { ArrowDown: per, ArrowUp: -per, ArrowRight: 1, ArrowLeft: -1 }[e.key];
            if (step === undefined) return;
            e.preventDefault();
            const next = all[i + step];
            if (next) next.focus(); else if (i + step < 0) { const s = body.querySelector(".sbb-search"); if (s) s.focus(); }
        }

        function pick(it) {
            remember(it.variable);
            shut();
            o.onPick(it.variable);
        }

        // -- markers to keep: adata.var ----------------------------------------------------------------

        const names = fields.markers || [];
        const picked = new Set(markersMode ? (o.selected || names) : []);
        const foot = h("footer.sbb-foot");
        const varInfo = fields.var || { names: [], columns: [] };
        const varColumns = (varInfo.names || []).length ? (varInfo.columns || []) : [];

        function stepMarkers(tab) {
            if (observer) observer.disconnect();
            body.textContent = "";
            if (varColumns.length) {
                body.append(h("div.sbb-tabs", { role: "tablist" },
                    h("button.sbb-tab" + (tab !== "var" ? ".is-on" : ""), { type: "button", role: "tab", onclick: () => stepMarkers("name") }, "By name"),
                    h("button.sbb-tab" + (tab === "var" ? ".is-on" : ""), { type: "button", role: "tab", onclick: () => stepMarkers("var") }, "By a column of adata.var")));
            }
            if (tab === "var") byColumn(); else byName();
            paintFoot();
        }

        function byName() {
            let q = "";
            const list = h("div.sbb-rows.is-dense");
            const search = searchField("Find a marker", (value) => { q = value; paint(); }, null);
            body.append(h("div.sbb-steprow", null, search.node,
                h("button.sbb-link", { type: "button", onclick: () => pasteBox() }, "Paste a list")), list);
            function paint() {
                list.textContent = "";
                names.filter((m) => !q || m.toLowerCase().includes(q)).forEach((m) => {
                    const node = h("button.sbb-row.sbb-checkrow" + (picked.has(m) ? ".is-on" : ""), { type: "button", role: "checkbox",
                        "aria-checked": picked.has(m) ? "true" : "false",
                        onclick: () => {
                            if (picked.has(m)) picked.delete(m); else picked.add(m);
                            node.classList.toggle("is-on", picked.has(m));
                            node.setAttribute("aria-checked", picked.has(m) ? "true" : "false");
                            paintFoot();
                        },
                        onkeydown: (e) => arrows(e, ".sbb-row") },
                    h("i.sbb-check", null, icon("check", "xs")), h("span.sbb-rname", null, m));
                    list.append(node);
                });
                if (!list.children.length) list.append(h("div.sbb-empty", null, "No marker matches “" + q + "”."));
            }
            paint();
            requestAnimationFrame(() => search.input.focus());
        }

        function pasteBox() {
            body.textContent = "";
            const area = h("textarea.sbb-paste", { placeholder: "CD4, CD8, CD45 (commas, spaces or one per line)", spellcheck: "false" });
            const note = h("p.sbb-note");
            const lower = new Map(names.map((m) => [m.toLowerCase(), m]));
            const read = () => {
                const words = area.value.split(/[\s,;]+/).map((w) => w.trim()).filter(Boolean);
                const found = [...new Set(words.map((w) => lower.get(w.toLowerCase())).filter(Boolean))];
                const missing = words.filter((w) => !lower.has(w.toLowerCase()));
                note.textContent = words.length ? plural(found.length, "marker") + " found"
                    + (missing.length ? "; not in this data: " + missing.slice(0, 8).join(", ") + (missing.length > 8 ? "…" : "") : "") : "";
                keep.disabled = !found.length;
                return found;
            };
            const keep = h("button.sbb-btn.is-primary", { type: "button", disabled: true,
                onclick: () => { const found = read(); picked.clear(); found.forEach((m) => picked.add(m)); stepMarkers("name"); } }, "Keep only these");
            area.addEventListener("input", read);
            body.append(h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back", onclick: () => stepMarkers("name") }, icon("chevL", "sm")),
                h("strong", null, "Paste a list")), area, note, h("div.sbb-steprow", null, h("span.sbb-grow"), keep));
            requestAnimationFrame(() => area.focus());
        }

        function byColumn() {
            const list = h("div.sbb-rows");
            varColumns.forEach((c) => list.append(h("button.sbb-row", { type: "button", onclick: () => byValue(c),
                onkeydown: (e) => arrows(e, ".sbb-row") },
            h("span.sbb-rname", null, c.name),
            h("span.sbb-rsub", null, c.kind === "number" ? "number" : new Set(c.values).size + " values"), h("span.sbb-rviz"))));
            body.append(h("p.sbb-note", null, "Choose markers by what adata.var records about them."), list);
        }

        function byValue(c) {
            if (observer) observer.disconnect();
            body.textContent = "";
            const index = (varInfo.names || []).map((m, i) => [m, i]).filter(([m]) => names.includes(m));
            let chosen = [];
            const result = h("p.sbb-note");
            const apply = h("button.sbb-btn.is-primary", { type: "button",
                onclick: () => { picked.clear(); chosen.forEach((m) => picked.add(m)); stepMarkers("name"); } });
            const say = () => {
                result.textContent = chosen.length ? plural(chosen.length, "marker") + ": " + chosen.slice(0, 10).join(", ") + (chosen.length > 10 ? "…" : "") : "No marker yet.";
                apply.textContent = "Keep these " + chosen.length;
                apply.disabled = !chosen.length;
            };
            body.append(h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back", onclick: () => stepMarkers("var") }, icon("chevL", "sm")),
                h("strong", null, c.name), h("span.sbb-label", null, "adata.var")));
            if (c.kind === "category") {
                const counts = new Map();
                index.forEach(([, i]) => counts.set(c.values[i], (counts.get(c.values[i]) || 0) + 1));
                const on = new Set();
                const list = h("div.sbb-rows");
                [...counts.entries()].sort((a, b) => b[1] - a[1]).forEach(([value, n]) => {
                    const node = h("button.sbb-row.sbb-checkrow", { type: "button", role: "checkbox", onclick: () => {
                        if (on.has(value)) on.delete(value); else on.add(value);
                        node.classList.toggle("is-on", on.has(value));
                        chosen = index.filter(([, i]) => on.has(c.values[i])).map(([m]) => m);
                        say(); } },
                    h("i.sbb-check", null, icon("check", "xs")), h("span.sbb-rname", null, value), h("span.sbb-rsub", null, plural(n, "marker")));
                    list.append(node);
                });
                body.append(list);
            } else {
                const values = index.map(([, i]) => c.values[i]).filter((v) => v !== null);
                const lo = values.length ? Math.min(...values) : 0, hi = values.length ? Math.max(...values) : 0;
                const from = h("input.sbb-num", { type: "text", inputmode: "decimal", value: String(+lo.toPrecision(4)), "aria-label": "From" });
                const to = h("input.sbb-num", { type: "text", inputmode: "decimal", value: String(+hi.toPrecision(4)), "aria-label": "To" });
                const reread = () => {
                    const a = Number(from.value), b = Number(to.value);
                    chosen = index.filter(([, i]) => c.values[i] !== null && c.values[i] >= a && c.values[i] <= b).map(([m]) => m);
                    say();
                };
                from.addEventListener("input", reread);
                to.addEventListener("input", reread);
                body.append(h("div.sbb-steprow", null, h("span.sbb-label", null, "From"), from, h("span.sbb-label", null, "to"), to));
                reread();
            }
            body.append(result, h("div.sbb-steprow", null, h("span.sbb-grow"), apply));
            say();
        }

        function paintFoot() {
            foot.textContent = "";
            const put = (...kids) => foot.append(...kids.filter(Boolean));
            put(h("span.sbb-count", null, picked.size + " of " + names.length + " markers"),
                h("button.sbb-link", { type: "button", onclick: () => { names.forEach((m) => picked.add(m)); stepMarkers("name"); } }, "All"),
                h("button.sbb-link", { type: "button", onclick: () => { picked.clear(); stepMarkers("name"); } }, "None"),
                h("span.sbb-grow"),
                h("button.sbb-btn", { type: "button", onclick: () => shut() }, "Cancel"),
                h("button.sbb-btn.is-primary", { type: "button", disabled: picked.size ? null : true, onclick: () => {
                    const list = names.filter((m) => picked.has(m));
                    shut();
                    o.onMarkers(list.length === names.length ? null : list);
                } }, "Done"));
        }

        let closed = false;
        function shut() {
            if (closed) return;
            closed = true;
            if (observer) observer.disconnect();
            clearTimeout(timer);
            let gone = false;
            const done = () => { if (gone) return; gone = true; panel.remove(); scrim.remove(); if (o.onClose) o.onClose(); };
            const out = panel.animate && !matchMedia("(prefers-reduced-motion: reduce)").matches
                ? panel.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateX(-8px)" }], { duration: 140, easing: "cubic-bezier(.4,0,1,1)" }) : null;
            if (out) { out.onfinish = done; setTimeout(done, 200); } else done();
        }

        if (markersMode) { panel.append(foot); stepMarkers("name"); } else stepKinds();
        return { close: shut, el: panel };
    }

    return { open, __test: { catalogue } };
})();
