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
    /** What the cells in no ROI are called (server/figures.py NO_ROI_WORDS). */
    const NO_ROI = { Outside: "Outside ROIs", "No regions": "No ROIs" };
    const ORDER = ["types", "rois", "markers", "gates", "numbers", "meta", "map"];

    /** Every variable the fields offer: {key, kind, label, hint, variable, profile, column}. */
    function catalogue(fields, gated, layer) {
        const out = [];
        const skip = new Set([fields.x_column, fields.y_column].filter(Boolean));
        (fields.columns || []).filter((c) => c.name !== "source_row" && c.kind !== "id").forEach((c) => {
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
        const markersMode = false;
        const layers = ["X", ...(fields.layers || []).filter((l) => l !== fields.gated && l !== "X"
            && !/^polarization[XY]$/.test(l))];   // the two parts of an arrow: no value of a marker to keep cells by
        let layer = layers.includes("log") ? "log" : "X";
        let items = catalogue(fields, o.gated, layer);
        const profiles = new Map();
        const wanted = new Set();
        let timer = 0;

        // Each part keeps its own pane: a condition half set survives a visit to the markers.
        const scroller = h("div.sbb-body");
        const cellsPane = h("div.sbb-pane");
        const markersPane = h("div.sbb-pane");
        scroller.append(cellsPane, markersPane);
        let body = cellsPane;
        const useCells = () => { setting = null; paintFoot(); body = cellsPane; cellsPane.textContent = ""; cellsPane.hidden = false; markersPane.hidden = true; };
        const useMarkers = () => { body = markersPane; markersPane.textContent = ""; markersPane.hidden = false; cellsPane.hidden = true; };
        const close = h("button.sbb-x", { type: "button", "aria-label": "Close", onclick: () => shut() }, icon("x", "sm"));
        const title = h("strong", null, o.title || "Subset");
        const sub = h("span", null, "From " + (o.parentName || "All cells"));
        const tabs = h("div.sbb-parts", { role: "tablist" });
        const count = h("span.sbb-count");
        const allDone = [count, h("span.sbb-grow"), h("button.sbb-btn.is-primary", { type: "button", onclick: () => shut() }, "Done")];
        const foot = h("footer.sbb-foot", null, ...allDone);
        // While a condition is set the foot is the condition's: its count, Cancel and Add. One way on at a time, and never
        // below the fold. `setting` is that foot and how the condition is applied: closing the panel keeps what was chosen.
        let setting = null;
        const paintFoot = () => foot.replaceChildren(...(setting && tab === "cells" ? setting.foot : allDone));
        const panel = h("section.sbb", { role: "dialog", "aria-label": "Edit " + (o.title || "subset") },
            h("header.sbb-head", null, h("div.sbb-title", null, title, sub), close), tabs, scroller, foot);
        // A click past the panel does what it was aimed at (a card, its +): the tree moves once the panel is gone, so
        // a second click found nothing there.
        const scrim = h("div.sbb-scrim", { onclick: (e) => {
            scrim.hidden = true;
            const under = document.elementFromPoint(e.clientX, e.clientY);
            const hit = under && under.closest("button, .sb-node");
            if (hit && host.contains(hit) && !panel.contains(hit)) hit.click();
            if (!closed) shut();
        } });
        host.append(scrim, panel);
        let tab = o.tab === "markers" ? "markers" : "cells";
        // What one feature is called on this data: a marker, or a gene on counts.
        const one = o.feature || "marker", One = one[0].toUpperCase() + one.slice(1);
        const titleOf = (k) => k === "markers" ? One + " expression" : KINDS[k].title;
        let pending = null;   // what a chosen condition goes to (a new row, or a row set again)

        const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver((entries) => {
            entries.forEach((e) => { if (e.isIntersecting && e.target._item && e.target._item.profile) wanted.add(e.target._item); });
            if (wanted.size) { clearTimeout(timer); timer = setTimeout(load, 80); }
        }, { root: scroller, rootMargin: "80px" }) : null;

        async function load() {
            const batch = [...wanted].filter((it) => !profiles.has(it.key)).slice(0, 48);
            wanted.clear();
            if (!batch.length || !o.profile) return;
            batch.forEach((it) => profiles.set(it.key, null));
            let answer = [];
            try { answer = await o.profile(batch.map((it) => it.profile)); } catch (err) { answer = []; }
            batch.forEach((it, i) => profiles.set(it.key, answer[i] || false));
            batch.forEach((it) => { const row = scroller.querySelector(`[data-key="${CSS.escape(it.key)}"]`); if (row) fill(row, it); });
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
            useCells();
            const counts = {};
            items.forEach((it) => { counts[it.kind] = (counts[it.kind] || 0) + 1; });
            const search = searchField("Search every column and " + one, (q) => { if (q) stepList(null, q); }, null);
            body.append(h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back to the cells", onclick: () => showCells() }, icon("chevL", "sm")),
                h("strong", null, "Add a condition"), h("span.sbb-label", null, "Step 1 of 3 · what to keep cells by")), search.node);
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
                h("span.sbb-kind-text", null, h("strong", null, titleOf(k)),
                    h("span", null, k === "map" ? meta.say : examples.join(", ") + (n > 3 ? " and " + (n - 3).toLocaleString() + " more" : ""))),
                k === "map" ? h("span.sbb-kind-count") : h("span.sbb-kind-count", null, n.toLocaleString()),
                icon("chevR", "xs")));
            });
            body.append(list);
            const from = (o.labeled || []).slice(0, 3);
            if (!counts.types && from.length) {
                body.append(h("p.sbb-note", null, "Cell types were made on " + from.join(", ") + ". Add a subset of it to choose by cell type."));
            }
            // The search waits to be clicked: the kinds and the list are read first.
        }

        // -- step 2: which one ----------------------------------------------------------------------------

        function stepList(kind, query) {
            if (observer) observer.disconnect();
            useCells();
            let q = query || "";
            const head = h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back", onclick: () => stepKinds() }, icon("chevL", "sm")),
                h("strong", null, kind ? titleOf(kind) : "Everything"));
            lastKind = kind;
            if (kind === "markers" && layers.length > 1) {
                head.append(h("span.sbb-grow"), h("span.sbb-label", null, "Values"), ...layers.map((l) => h("button.sbb-seg" + (l === layer ? ".is-on" : ""), {
                    type: "button", onclick: () => { layer = l; items = catalogue(fields, o.gated, layer); stepList(kind, q); } }, l)));
            }
            const list = h("div.sbb-list");
            const search = searchField(kind === "rois" ? "Find an ROI column" : kind ? "Find a " + titleOf(kind).toLowerCase() : "Search every column and " + one,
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
                    if (!kind) list.append(h("div.sbb-group", null, titleOf(k), h("span", null, String(rows.length))));
                    const grid = h("div.sbb-rows" + (k === "markers" || k === "gates" ? ".is-dense" : rows.some((it) => String(it.label).length > 14) ? ".is-long" : ""));
                    rows.slice(0, 600).forEach((it) => grid.append(row(it)));
                    list.append(grid);
                    if (rows.length > 600) list.append(h("div.sbb-more", null, (rows.length - 600).toLocaleString() + " more: type to narrow"));
                });
            }
            paintRows();
            // The search waits to be clicked: the kinds and the list are read first.
        }

        function row(it) {
            const node = h("button.sbb-row", { type: "button", "data-key": it.key, onclick: () => pick(it),
                onkeydown: (e) => arrows(e, ".sbb-row") },
            h("span.sbb-rname", null, it.label), h("span.sbb-rsub", null, it.hint || ""));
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
            const done = pending;
            if (it.variable.type === "polygon") { if (done) done({ draw: true }); return; }
            stepSet(it.variable, null, done, it.kind);
        }

        // -- markers to keep: adata.var ----------------------------------------------------------------

        const names = fields.markers || [];
        const picked = new Set((o.markers && o.markers.selected) || names);
        let pickedAtOpen = [...picked].sort().join("\n");
        let lastKind = null;
        const varInfo = fields.var || { names: [], columns: [] };
        const varColumns = (varInfo.names || []).length ? (varInfo.columns || []) : [];

        function stepMarkers(tab) {
            if (observer) observer.disconnect();
            useMarkers();
            if (varColumns.length) {
                body.append(h("div.sbb-tabs", { role: "tablist" },
                    h("button.sbb-tab" + (tab !== "var" ? ".is-on" : ""), { type: "button", role: "tab", onclick: () => stepMarkers("name") }, "By name"),
                    h("button.sbb-tab" + (tab === "var" ? ".is-on" : ""), { type: "button", role: "tab", onclick: () => stepMarkers("var") }, "By a column of adata.var")));
            }
            if (tab === "var") byColumn(); else byName();
            paintMarkersBar();
        }

        function byName() {
            let q = "";
            const grid = h("div.sbb-mgrid", { role: "group", "aria-label": One + "s" });
            const search = searchField("Find a " + one, (value) => { q = value; paint(); }, null);
            body.append(h("div.sbb-steprow", null, search.node,
                h("button.sbb-link", { type: "button", onclick: () => pasteBox() }, "Paste a list")), grid);
            let drag = null;   // {on}: what a drag sets every pill it crosses to
            const set = (pill, m, on) => {
                if (on) picked.add(m); else picked.delete(m);
                pill.classList.toggle("is-on", on);
                pill.setAttribute("aria-checked", on ? "true" : "false");
            };
            const up = () => { if (drag) { drag = null; paintMarkersBar(); } window.removeEventListener("pointerup", up); };
            function paint() {
                grid.textContent = "";
                // At most PILLS drawn (5,000 markers made 5,000 pills and 15,000 listeners per keystroke); a search
                // or Paste a list reaches the rest.
                const PILLS = 400;
                const matches = names.filter((m) => !q || m.toLowerCase().includes(q));
                matches.slice(0, PILLS).forEach((m) => {
                    const pill = h("button.sbb-mpill" + (picked.has(m) ? ".is-on" : ""), { type: "button", role: "checkbox",
                        "aria-checked": picked.has(m) ? "true" : "false" }, h("i.sbb-dot", null, icon("check", "xs")), h("span", null, m));
                    pill.addEventListener("pointerdown", (e) => {
                        if (e.button !== 0) return;
                        e.preventDefault();
                        drag = { on: !picked.has(m) };
                        set(pill, m, drag.on);
                        window.addEventListener("pointerup", up);
                    });
                    pill.addEventListener("pointerenter", () => { if (drag) set(pill, m, drag.on); });
                    pill.addEventListener("keydown", (e) => {
                        if (e.key === " " || e.key === "Enter") { e.preventDefault(); set(pill, m, !picked.has(m)); paintMarkersBar(); }
                    });
                    grid.append(pill);
                });
                if (!grid.children.length) grid.append(h("div.sbb-empty", null, "No " + one + " matches “" + q + "”."));
                else if (matches.length > PILLS) {
                    grid.append(h("div.sbb-empty", null, "First " + PILLS + " of " + matches.length.toLocaleString()
                        + " · search, or Paste a list"));
                }
            }
            paint();
            requestAnimationFrame(() => search.input.focus());
        }

        function pasteBox() {
            useMarkers();
            const area = h("textarea.sbb-paste", { placeholder: "CD4, CD8, CD45 (commas, spaces or one per line)", spellcheck: "false" });
            const note = h("p.sbb-note");
            const lower = new Map(names.map((m) => [m.toLowerCase(), m]));
            const read = () => {
                const words = area.value.split(/[\s,;]+/).map((w) => w.trim()).filter(Boolean);
                const found = [...new Set(words.map((w) => lower.get(w.toLowerCase())).filter(Boolean))];
                const missing = words.filter((w) => !lower.has(w.toLowerCase()));
                note.textContent = words.length ? plural(found.length, one) + " found"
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
            const list = h("div.sbb-rows" + (varColumns.some((c) => c.name.length > 14) ? ".is-long" : ""));
            varColumns.forEach((c) => list.append(h("button.sbb-row", { type: "button", onclick: () => byValue(c),
                onkeydown: (e) => arrows(e, ".sbb-row") },
            h("span.sbb-rname", null, c.name),
            h("span.sbb-rsub", null, c.kind === "number" ? "number" : new Set(c.values).size + " values"), h("span.sbb-rviz"))));
            body.append(h("p.sbb-note", null, "Choose " + one + "s by what adata.var records about them."), list);
        }

        function byValue(c) {
            if (observer) observer.disconnect();
            useMarkers();
            const index = (varInfo.names || []).map((m, i) => [m, i]).filter(([m]) => names.includes(m));
            let chosen = [];
            const result = h("p.sbb-note");
            const apply = h("button.sbb-btn.is-primary", { type: "button",
                onclick: () => { picked.clear(); chosen.forEach((m) => picked.add(m)); stepMarkers("name"); } });
            const say = () => {
                result.textContent = chosen.length ? plural(chosen.length, one) + ": " + chosen.slice(0, 10).join(", ") + (chosen.length > 10 ? "…" : "") : "No " + one + " yet.";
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
                const list = h("div.sbb-rows.is-long");
                [...counts.entries()].sort((a, b) => b[1] - a[1]).forEach(([value, n]) => {
                    const node = h("button.sbb-row.sbb-checkrow", { type: "button", role: "checkbox", onclick: () => {
                        if (on.has(value)) on.delete(value); else on.add(value);
                        node.classList.toggle("is-on", on.has(value));
                        chosen = index.filter(([, i]) => on.has(c.values[i])).map(([m]) => m);
                        say(); } },
                    h("i.sbb-check", null, icon("check", "xs")), h("span.sbb-rname", null, value), h("span.sbb-rsub", null, plural(n, one)));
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

        /** The markers' bar: how many are kept, All, None. */
        function paintMarkersBar() {
            const bar = body.querySelector(".sbb-mbar") || h("div.sbb-mbar");
            bar.textContent = "";
            bar.append(h("span.sbb-mcount", null, picked.size + " of " + names.length + " " + one + "s kept"),
                h("button.sbb-link", { type: "button", onclick: () => { names.forEach((m) => picked.add(m)); stepMarkers("name"); } }, "All"),
                h("button.sbb-link", { type: "button", onclick: () => { picked.clear(); stepMarkers("name"); } }, "None"));
            if (!bar.isConnected) body.prepend(bar);
            paintTabs();
            commitMarkers();
        }

        /** The markers chosen, given to the sheet as they change: its card beside the panel says the same. None
         *  is not a choice, so it waits for the first marker. */
        function commitMarkers() {
            const now = [...picked].sort().join("\n");
            if (now === pickedAtOpen || !picked.size || !o.markers) return;
            pickedAtOpen = now;
            const list = names.filter((m) => picked.has(m));
            o.markers.onChange(list.length === names.length ? null : list);
        }

        // -- the panel's two parts ------------------------------------------------------------------------

        function paintTabs() {
            tabs.textContent = "";
            const conditions = editor ? editor.count() : 0;
            const part = (id, n, name, slot, say) => h("button.sbb-part" + (tab === id ? ".is-on" : ""), { type: "button", role: "tab",
                "aria-selected": tab === id ? "true" : "false", onclick: () => setTab(id) },
            h("span.sbb-part-n", null, String(n)), h("span.sbb-part-text", null, h("strong", null, name, h("span", null, slot)), h("span", null, say)));
            tabs.append(part("cells", 1, "Cells", "adata.obs", conditions ? plural(conditions, "condition") : "Every cell of its parent"),
                part("markers", 2, One + "s", "adata.var", picked.size === names.length ? "All " + names.length : picked.size + " of " + names.length));
        }

        function setTab(next) {
            if (tab === "markers" && next !== "markers") commitMarkers();
            tab = next;
            paintFoot();
            if (tab === "markers") {
                if (markersPane.childElementCount) { body = markersPane; markersPane.hidden = false; cellsPane.hidden = true; } else stepMarkers("name");
            } else if (cellsPane.childElementCount) { body = cellsPane; cellsPane.hidden = false; markersPane.hidden = true; } else showCells();
            paintTabs();
            if (o.onTab) o.onTab(tab);
        }

        // -- cells: the conditions, set in steps -----------------------------------------------------------

        let editor = null;
        function showCells() {
            if (observer) observer.disconnect();
            useCells();
            tab = "cells";
            const host = h("div.sbb-cells");
            body.append(host);
            editor = window.ScimapSubsetFilter.editor(host, {
                fields: () => fields, gated: () => o.gated, parentName: () => o.parentName || "All cells",
                onChange: (group) => { o.filter.onChange(group); paintTabs(); },
                pickVariable: (anchor, done) => { pending = done; stepKinds(); },
                editRow: (row, done) => { pending = done; stepSet(window.ScimapSubsetFilter.variableOf(row.leaf, o.gated), row, done, null); },
                drawOnMap: (row, after) => {
                    panel.hidden = true; scrim.hidden = true;
                    o.drawOnMap(row, () => { panel.hidden = false; scrim.hidden = false; after(); showCells(); });
                },
            });
            editor.set(o.filter.group);
            paintTabs();
        }

        // -- step 3: set the condition --------------------------------------------------------------------

        function stepSet(variable, row, done, kind) {
            const F = window.ScimapSubsetFilter;
            if (observer) observer.disconnect();
            useCells();
            const made = { leaf: row ? JSON.parse(JSON.stringify(row.leaf)) : F.leafFor(variable, o.gated), neg: row ? Boolean(row.neg) : false };
            // Cells are kept by a marker they are high in: a new condition starts there.
            if (!row && variable.type === "marker") F.applyOperator(made, "atLeast");
            const name = variable.type === "gate" ? variable.name + " gate" : variable.name;
            body.append(h("div.sbb-steprow", null,
                h("button.sbb-back", { type: "button", "aria-label": "Back", onclick: () => (row ? showCells() : stepList(kind || lastKind, "")) }, icon("chevL", "sm")),
                h("strong", null, name), h("span.sbb-label", null, row ? "Change the condition" : "Step 3 of 3 · which cells")));
            const ops = h("div.sbb-ops");
            const value = h("div.sbb-value");
            const preview = h("p.sbb-preview");
            const keep = () => { if (!F.complete(made.leaf)) return false; if (done) done(made); return true; };
            const apply = h("button.sbb-btn.is-primary", { type: "button", onclick: () => { if (keep()) showCells(); } },
                row ? "Save the condition" : "Add the condition");
            body.append(ops, value);
            setting = { keep: () => touched && keep(), foot: [preview, h("span.sbb-grow"),
                h("button.sbb-btn", { type: "button", onclick: () => showCells() }, "Cancel"), apply] };
            paintFoot();
            const profileKey = variable.type === "obs" ? { obs: variable.name }
                : variable.type === "marker" ? Object.assign({ marker: variable.name }, variable.layer ? { layer: variable.layer } : {})
                    : variable.type === "gate" ? { marker: variable.name, layer: o.gated } : null;
            let summary = null;
            let currentOp = !row && variable.type === "marker" ? "atLeast" : F.operatorOf({ leaf: made.leaf, neg: made.neg }, fields, o.gated);
            if (profileKey && o.profile) {
                o.profile([profileKey], { bins: 48, maxCategories: 300 }).then((answer) => { summary = answer[0] || null; paintValue(); }).catch(() => {});
            }
            let previewTimer = 0;
            const first = JSON.stringify([made.leaf, made.neg]);
            let touched = false;
            const ask = () => {
                touched = JSON.stringify([made.leaf, made.neg]) !== first;
                apply.disabled = !F.complete(made.leaf);
                clearTimeout(previewTimer);
                if (!F.complete(made.leaf) || !o.preview) { preview.textContent = ""; return; }
                previewTimer = setTimeout(async () => {
                    const alone = made.neg ? { not: made.leaf } : made.leaf;
                    try {
                        const found = await o.preview(alone, editor ? editor.exprWith(row, made) : alone);
                        preview.textContent = "";
                        preview.append(...[h("b", null, found.alone.toLocaleString()), " of " + found.of.toLocaleString() + " cells meet it",
                            found.combined !== found.alone ? h("span", null, " · " + found.combined.toLocaleString() + " with the other conditions") : null].filter(Boolean));
                    } catch (err) { preview.textContent = ""; }
                }, 180);
            };
            function paintOps() {
                ops.textContent = "";
                const list = F.operators(variable, fields);
                const segs = h("div.sbb-segs", { role: "radiogroup" });
                list.forEach((op) => segs.append(h("button.sbb-seg" + (op.id === currentOp ? ".is-on" : ""), { type: "button", role: "radio",
                    "aria-checked": op.id === currentOp ? "true" : "false", onclick: () => {
                        const r = { leaf: made.leaf, neg: made.neg };
                        F.applyOperator(r, op.id);
                        made.leaf = r.leaf; made.neg = r.neg; currentOp = op.id;
                        paintOps(); paintValue();
                    } }, op.label)));
                if (list.length > 1) ops.append(segs);
                // "is none of" says it already; a filter saved with the switch on keeps it.
                if (variable.type !== "gate" && variable.type !== "polygon" && (made.neg || !list.some((op) => op.id === "none"))) {
                    ops.append(h("span.sbb-grow"), h("button.sbb-toggle" + (made.neg ? ".is-on" : ""), { type: "button", role: "switch",
                        "aria-checked": made.neg ? "true" : "false", onclick: () => { made.neg = !made.neg; paintOps(); ask(); } },
                    h("i"), h("span", null, "Leave these out")));
                }
            }
            function paintValue() {
                value.textContent = "";
                const op = currentOp;
                const leaf = made.leaf;
                if (variable.type === "gate") {
                    const s = positive(summary);
                    value.append(h("p.sbb-note", null, s === null ? "" : Math.round(s * 100) + "% of the cells in " + (o.parentName || "All cells") + " are positive by the gate."));
                } else if (op === "any" || op === "none") {
                    const key = op === "none" ? "not" : "in";
                    const picked2 = new Set((leaf[key] || []).map(String));
                    const counted = summary && summary.kind === "category" ? summary.values : [];
                    const colors = ((fields.columns || []).find((c) => c.name === variable.name) || {}).colors || {};
                    const known = counted.map((v) => v.value);
                    (((fields.columns || []).find((c) => c.name === variable.name) || {}).categories || []).forEach((v) => { if (!known.includes(String(v))) known.push(String(v)); });
                    // The ROIs first; the cells in none of them last, in words.
                    const inRois = ((fields.columns || []).find((c) => c.name === variable.name) || {}).role === "regions";
                    const word = (v) => (inRois && NO_ROI[v]) || v;
                    if (inRois) known.sort((a, b) => Number(a in NO_ROI) - Number(b in NO_ROI));
                    const byValue = new Map(counted.map((v) => [v.value, v]));
                    const max = Math.max(1, ...counted.map((v) => v.kept));
                    let q = "";
                    const list = h("div.sbb-rows.is-long");
                    const paintList = () => {
                        list.textContent = "";
                        known.filter((v) => !q || word(v).toLowerCase().includes(q)).forEach((v) => {
                            const c = byValue.get(v);
                            const node = h("button.sbb-row.sbb-checkrow.sbb-valrow" + (picked2.has(v) ? ".is-on" : ""), { type: "button", role: "checkbox",
                                onclick: () => { if (picked2.has(v)) picked2.delete(v); else picked2.add(v); leaf[key] = known.filter((x) => picked2.has(x)); node.classList.toggle("is-on"); ask(); } },
                            h("i.sbb-check", null, icon("check", "xs")),
                            // The name in its own span: a flex row's bare text cannot end in an ellipsis, so a long name was cut mid-letter.
                            h("span.sbb-rname", { title: v }, colors[v] ? h("i.sbb-swatch", { style: { background: colors[v] } }) : null, h("span.sbb-rtext", null, word(v))),
                            h("span.sbb-vbar", null, h("i", { style: { width: c ? Math.round(100 * c.kept / max) + "%" : "0%" } })),
                            h("span.sbb-rsub", null, c ? c.kept.toLocaleString() : ""));
                            list.append(node);
                        });
                    };
                    if (known.length > 10) value.append(searchField("Find a value", (x) => { q = x; paintList(); }, null).node);
                    value.append(h("p.sbb-note", null, summary ? "Cells in " + (o.parentName || "All cells") : "Counting…"), list);
                    paintList();
                } else if (op === "between" || op === "atLeast" || op === "atMost") {
                    const set = (a, b) => { if (op !== "atMost") leaf.min = a; if (op !== "atLeast") leaf.max = b; paintValue(); ask(); };
                    value.append(h("p.sbb-note", { "data-cue": "value" }, op === "between" ? "Drag across the bars, or type the numbers." : "Click on the bars, or type the number."),
                        F.histogram(summary, op === "atMost" ? null : leaf.min, op === "atLeast" ? null : leaf.max, set, op, 80));
                    const field = (which) => {
                        const input = h("input.sbb-num", { type: "text", inputmode: "decimal", value: leaf[which] === null || leaf[which] === undefined ? "" : String(leaf[which]),
                            placeholder: "—", "aria-label": which === "min" ? "From" : "To" });
                        input.addEventListener("change", () => { const v = input.value.trim() === "" ? null : Number(input.value); if (v === null || Number.isFinite(v)) { leaf[which] = v; paintValue(); ask(); } });
                        input.addEventListener("keydown", (e) => { if (e.key === "Enter") input.blur(); });
                        return input;
                    };
                    const put = (...kids) => h("div.sbb-range", null, ...kids.filter(Boolean));
                    value.append(put(op !== "atMost" ? h("span.sbb-label", null, op === "atLeast" ? "At least" : "From") : null, op !== "atMost" ? field("min") : null,
                        op !== "atLeast" ? h("span.sbb-label", null, op === "atMost" ? "At most" : "to") : null, op !== "atLeast" ? field("max") : null));
                } else if (op === "contains" || op === "oneOf") {
                    const input = h("input.sbb-num.is-wide", { type: "text", placeholder: op === "contains" ? "Text" : "Values, separated by commas",
                        value: op === "contains" ? (leaf.contains || "") : (leaf.in || []).join(", ") });
                    input.addEventListener("input", () => { if (op === "contains") leaf.contains = input.value.trim(); else leaf.in = input.value.split(",").map((x) => x.trim()).filter(Boolean); ask(); });
                    value.append(input);
                }
                ask();
            }
            paintOps();
            paintValue();
        }

        let closed = false;
        function shut() {
            if (closed) return;
            commitMarkers();
            if (setting) { setting.keep(); setting = null; }
            closed = true;
            if (observer) observer.disconnect();
            clearTimeout(timer);
            let gone = false;
            const done = () => { if (gone) return; gone = true; panel.remove(); scrim.remove(); if (o.onClose) o.onClose(); };
            const out = panel.animate && !matchMedia("(prefers-reduced-motion: reduce)").matches
                ? panel.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateX(-8px)" }], { duration: 140, easing: "cubic-bezier(.4,0,1,1)" }) : null;
            if (out) { out.onfinish = done; setTimeout(done, 200); } else done();
        }

        if (tab === "markers") stepMarkers("name"); else showCells();
        // A new subset opens on Add a condition: the editor's own link, so the condition lands as any other.
        if (o.add && tab === "cells") { const link = body.querySelector(".sb-adds .sb-link"); if (link) link.click(); }
        return {
            close: shut, el: panel,
            /** The subset's count, from the sheet's counts: the footer's line. */
            setCount(text) { count.textContent = text || ""; },
            /** The subset's name, renamed on the card or in the tree while the panel is open: its header. */
            setTitle(text) {
                const name = text || "Subset";
                if (title.textContent !== name) title.textContent = name;
                panel.setAttribute("aria-label", "Edit " + name);
            },
            /** Open a condition of the card for setting again. */
            edit(row) { if (editor) { setTab("cells"); } },
        };
    }

    return { open, __test: { catalogue } };
})();
