// View data > Distributions: how the values of markers and numeric columns spread.
//
// One bar of controls: what to show (one or more markers or numeric columns),
// the layer, what to split it by (nothing, the image, any label column, or
// the cells selected on the Spatial tab against the rest), and the kind of
// plot (histogram, density, violin, box). Below, one panel per feature: the
// plot, then each group's numbers (cells, mean, median, spread). The server
// bins and summarises (POST dataview/distribution); no value ever comes to
// the page one cell at a time, and nothing is tested or written: this is for
// looking, the notebook is for analysis.
//
// Public: ScimapDataDist.mount(host, shared) -> {destroy, shown}
window.ScimapDataDist = (function () {
    "use strict";
    const { h, icon } = window.ScimapDom;
    const fmt = (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : window.ScimapDom.n(v));
    const exact = (v) => (window.ScimapFormat ? window.ScimapFormat.exact(v) : window.ScimapDom.n(v));

    const KINDS = [
        { value: "hist", icon: "hist", tip: "Histogram" },
        { value: "density", icon: "density", tip: "Density" },
        { value: "violin", icon: "violin", tip: "Violin" },
        { value: "box", icon: "columns", tip: "Box" },
    ];
    //: Groups with no colour of their own (not a label column): SCIMAP Pro's Okabe-Ito, then Vega.
    const FALLBACK = ["#0072B2", "#C68800", "#009E73", "#CC79A7", "#4A9CCB", "#D55E00", "#9F9728", "#606060",
        "#1f77b4", "#E9730C", "#279e68", "#d62728", "#aa40fc", "#8c564b", "#D770B8", "#93994D"];
    const SELECTION = "__selection__";
    const KEY = "plexora:scimap-dv-dist";
    const MAX_ROWS = 500000;

    function num(v, digits) {
        if (v === null || v === undefined || !Number.isFinite(v)) return "—";
        const a = Math.abs(v);
        const d = digits !== undefined ? digits : a >= 100 ? 1 : a >= 1 ? 2 : 3;
        return v.toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: 0 });
    }

    //: Names past this many characters lose their middle: image ids share a long start
    //: and differ at its end (`..._s1`, `..._s2`), so the end stays.
    const NAME_MAX = 30;
    function short(name, max) {
        const s = String(name), m = max || NAME_MAX;
        if (s.length <= m) return s;
        const tail = Math.floor((m - 1) * 0.45);
        return s.slice(0, m - 1 - tail) + "…" + s.slice(s.length - tail);
    }

    /** The legend above the plot, never over it: names shortened (in full on hover) and
     *  the top margin grown by the rows the legend wraps into at this width. */
    function fitLegend(plot, layout, data) {
        if (!layout.showlegend) return;
        const font = 11, row = 19, swatch = 46;
        const width = Math.max(200, (plot.clientWidth || 500) - 8);
        let rows = 1, used = 0;
        data.forEach((t) => {
            if (!t || t.showlegend === false || !t.name) return;
            const full = t.name;
            t.name = short(full);
            if (t.name !== full && !t.hovertemplate) t.hovertemplate = full + "<br>%{x:.3g}: %{y:.3g}<extra></extra>";
            const w = swatch + t.name.length * font * 0.6;
            if (used && used + w > width) { rows += 1; used = 0; }
            used += w;
        });
        layout.legend = Object.assign({}, layout.legend, { orientation: "h", x: 0, xanchor: "left", y: 1, yanchor: "bottom" });
        layout.margin = Object.assign({}, layout.margin, { t: 10 + rows * row });
        layout.height = (layout.height || 280) + rows * row;
    }

    function mount(host, shared) {
        const root = h("div.sm-dvd");
        host.append(root);
        let alive = true;
        let seq = 0;
        let offer = null; // GET dataview/features
        // Kept per notebook across visits, as the sheet keeps its tab (scimapData.js).
        const key = KEY + ":" + shared.nbId;
        let kept = {};
        try { kept = JSON.parse(localStorage.getItem(key) || "{}") || {}; } catch (_) { kept = {}; }
        const st = Object.assign({ features: [], layer: null, by: null, kind: "hist", only: false, combine: false }, kept);
        const save = () => { try { localStorage.setItem(key, JSON.stringify(st)); } catch (_) { /* private mode */ } };

        const bar = h("div.sm-dvd-bar");
        const out = h("div.sm-dvd-out");
        root.append(bar, out);
        const off = shared.on((what) => {
            if (what === "data") { offer = null; start(); }
            if (what === "selection") {
                if (!shared.selection && (st.by === SELECTION || st.only)) { if (st.by === SELECTION) st.by = null; st.only = false; save(); }
                paintBar();
                if (st.by === SELECTION || st.only || shared.selection) draw();
            }
        });

        async function start() {
            out.innerHTML = "";
            out.append(h("div.sm-dv-loading", null, h("span.sm-spin"), "Reading what can be shown…"));
            try {
                const a = await shared.call("GET", "/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/features?data=" + encodeURIComponent(shared.dataId));
                if (!alive) return;
                offer = a.features || a;
            } catch (err) {
                if (!alive) return;
                out.innerHTML = "";
                out.append(h("p.sm-dvd-empty", null, err.message));
                return;
            }
            const all = new Set([...(offer.markers || []), ...(offer.numbers || [])]);
            st.features = (st.features || []).filter((f) => all.has(f));
            if (!st.features.length) st.features = (offer.markers || offer.numbers || []).slice(0, 1);
            if (st.layer && !(offer.layers || []).includes(st.layer)) st.layer = null;
            const cats = new Set((offer.categories || []).map((c) => c.name));
            if (st.by && st.by !== SELECTION && !cats.has(st.by)) st.by = null;
            paintBar();
            draw();
        }

        // -- the controls --

        function chip(label, value, onclick, opts) {
            const o = opts || {};
            return h("button.sm-dvd-chip" + (o.on ? ".is-on" : ""), { type: "button", onclick, "data-tooltip": o.tip || null },
                h("span.sm-dvd-chip-k", null, label), h("span.sm-dvd-chip-v", null, value), icon("chevD", "xs"));
        }

        function paintBar() {
            bar.innerHTML = "";
            if (!offer) return;
            const markers = offer.markers || [];
            const numbers = offer.numbers || [];
            const items = markers.map((m) => ({ value: m, label: m })).concat(numbers.map((n) => ({ value: n, label: n + " (column)" })));
            const shownNames = st.features.length > 2 ? st.features.slice(0, 2).join(", ") + " +" + (st.features.length - 2) : st.features.join(", ") || "Choose";
            const what = chip("Show", shownNames, (e) => window.ScimapUi.pickList(e.currentTarget, { title: "Show", noun: "features", multiple: true,
                items, value: st.features, onChange: (v) => { st.features = v.slice(0, 8); save(); paintBar(); draw(); } }));
            const anyMarker = st.features.some((f) => markers.includes(f));
            const layers = offer.layers || [];
            const layer = anyMarker && layers.length > 1 ? chip("Layer", st.layer || offer.default_layer || layers[0], (e) => window.ScimapUi.pickList(e.currentTarget, {
                title: "Layer", noun: "layers", items: layers, value: st.layer || offer.default_layer || layers[0],
                onChange: (v) => { st.layer = v; save(); paintBar(); draw(); } })) : null;
            const groups = [{ value: "", label: "Nothing (all cells together)" }]
                .concat(shared.selection ? [{ value: SELECTION, label: "Selected cells vs the rest" }] : [])
                .concat((offer.categories || []).map((c) => ({ value: c.name, label: c.name + " · " + c.n + (c.n === 1 ? " group" : " groups") })));
            const byLabel = st.by === SELECTION ? "Selected vs rest" : st.by || "Nothing";
            const by = chip("Split by", byLabel, (e) => window.ScimapUi.pickList(e.currentTarget, { title: "Split by", noun: "columns",
                items: groups, value: st.by || "", onChange: (v) => { st.by = v || null; save(); paintBar(); draw(); } }));
            const only = shared.selection && st.by !== SELECTION ? h("button.sm-dvd-only" + (st.only ? ".is-on" : ""), { type: "button",
                "aria-pressed": String(st.only), "data-tooltip": "Only the cells selected on the Spatial tab",
                onclick: () => { st.only = !st.only; save(); paintBar(); draw(); } }, icon("lasso", "xs"), "Selected only") : null;
            // Several features: one plot each, or all on one (owner 2026-12-04).
            const combine = st.features.length > 1 ? h("button.sm-dvd-only" + (st.combine ? ".is-on" : ""), { type: "button",
                "aria-pressed": String(st.combine), "data-tooltip": "All the features on one plot",
                onclick: () => { st.combine = !st.combine; save(); paintBar(); redraw(); } }, icon("layers", "xs"), "Combine") : null;
            const kinds = window.ScimapUi.segmented({ label: "Plot", className: "sm-dvd-kinds",
                choices: KINDS.map((k) => ({ value: k.value, label: k.tip })), value: st.kind,
                onChange: (v) => { st.kind = v; save(); redraw(); } });
            // Element.append writes "null" for a null: only the controls that apply.
            bar.append(...[what, layer, by, only, h("span.sm-spacer"), combine, kinds.node].filter(Boolean));
        }

        // -- reading and drawing --

        let last = null; // the last payload, redrawn as another kind without reading again

        async function draw() {
            if (!offer || !st.features.length) { out.innerHTML = ""; out.append(h("p.sm-dvd-empty", null, "Choose a marker or a numeric column to show.")); return; }
            const mine = ++seq;
            out.classList.add("is-busy");
            if (!out.childNodes.length || !last) { out.innerHTML = ""; out.append(h("div.sm-dv-loading", null, h("span.sm-spin"), "Reading the values…")); }
            const body = { data: shared.dataId, features: st.features, layer: st.layer || null, group_by: st.by || null };
            const sel = shared.selection;
            if (sel && (st.only || st.by === SELECTION)) {
                if (sel.count > MAX_ROWS) { out.classList.remove("is-busy"); shared.ws.toast("The selection is too large to split here; select fewer than " + fmt(MAX_ROWS) + " cells."); return; }
                body.rows = Array.from(sel.rows);
                // `rows` alone narrows to the selection; with the sentinel it splits selected from the rest.
                if (st.by === SELECTION) body.group_by = SELECTION;
            }
            try {
                const a = await shared.call("POST", "/api/notebooks/" + encodeURIComponent(shared.nbId) + "/dataview/distribution", body);
                if (mine !== seq || !alive) return;
                last = a.distribution || a;
                await redraw();
            } catch (err) {
                if (mine !== seq || !alive) return;
                out.innerHTML = "";
                out.append(h("p.sm-dvd-empty.is-err", null, icon("warning", "xs"), err.message));
            } finally {
                if (mine === seq) out.classList.remove("is-busy");
            }
        }

        async function redraw() {
            if (!last) return;
            const Plotly = await window.ScimapFigures.plotly();
            if (!alive) return;
            out.querySelectorAll(".sm-dvd-plot").forEach((d) => { try { Plotly.purge(d); } catch (_) { /* gone */ } });
            out.innerHTML = "";
            const feats = last.features || [];
            out.classList.toggle("is-two", feats.length > 1);
            const notes = [last.note, last.unassigned ? fmt(last.unassigned) + " cells have no value in " + last.group_by + " and are not drawn." : null].filter(Boolean);
            if (notes.length) out.append(h("p.sm-dvd-note", null, notes.join(" ")));
            if (st.combine && feats.length > 1) {
                out.classList.remove("is-two");
                out.append(combinedPanel(feats, Plotly));
            } else feats.forEach((f) => out.append(panel(f, Plotly)));
        }

        function colorOf(g, i) {
            if (g.color) return g.color;
            if (g.name === "Other cells") return "#b9c0cb";
            return FALLBACK[i % FALLBACK.length];
        }

        function panel(f, Plotly) {
            const plot = h("div.sm-dvd-plot");
            const groups = f.groups || [];
            const head = h("header.sm-dvd-panel-head", null, h("h3", null, f.name),
                h("span.sm-dvd-panel-sub", null, (f.kind === "marker" ? "marker" + (f.layer ? " · " + f.layer : "") : "column") +
                    (f.clip ? " · " + num(f.clip[0]) + " to " + num(f.clip[1]) + " (middle 99%)" : "")));
            const node = h("section.sm-dvd-panel", null, head, plot, stats(groups));
            requestAnimationFrame(() => {
                if (!plot.isConnected) return;
                const { data, layout } = figure(f, groups);
                fitLegend(plot, layout, data);
                Plotly.newPlot(plot, data, layout, { displaylogo: false, displayModeBar: false, responsive: true });
            });
            return node;
        }

        function figure(f, groups) {
            const edges = f.edges || [];
            const centres = edges.slice(0, -1).map((e, i) => (e + edges[i + 1]) / 2);
            const width = edges.length > 1 ? edges[1] - edges[0] : 1;
            const font = { family: "Inter, system-ui, sans-serif", size: 11, color: "#475467" };
            const axis = { gridcolor: "#eef0f4", zerolinecolor: "#e4e7ee", linecolor: "#d0d5dd", tickfont: font };
            const layout = { margin: { l: 52, r: 12, t: 8, b: 40 }, height: 280, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
                font, showlegend: groups.length > 1 && (st.kind === "hist" || st.kind === "density"),
                legend: { orientation: "h", y: 1.12, x: 0, font }, hovermode: "closest",
                xaxis: Object.assign({}, axis), yaxis: Object.assign({}, axis) };
            let data = [];
            if (st.kind === "hist" || st.kind === "density") {
                const share = groups.length > 1; // compare shapes, not sizes
                data = groups.map((g, i) => {
                    const c = colorOf(g, i);
                    if (st.kind === "hist") {
                        const total = (g.hist || []).reduce((a, b) => a + b, 0) || 1;
                        return { type: "bar", x: centres, y: share ? g.hist.map((v) => (v / total) * 100) : g.hist, width, name: g.name,
                            marker: { color: c, opacity: share ? 0.55 : 0.85, line: { width: 0 } },
                            hovertemplate: g.name + "<br>%{x:.3g}: %{y:.3g}" + (share ? "%" : " cells") + "<extra></extra>" };
                    }
                    if (!g.density) return null; // too few values, or all the same, for a curve
                    return { type: "scatter", mode: "lines", x: centres, y: g.density, name: g.name, line: { color: c, width: 2, shape: "spline" },
                        fill: groups.length === 1 ? "tozeroy" : "none", fillcolor: c + "22", hovertemplate: g.name + "<br>%{x:.3g}<extra></extra>" };
                }).filter(Boolean);
                layout.barmode = "overlay";
                layout.xaxis.title = { text: f.name, font };
                layout.yaxis.title = { text: st.kind === "density" ? "Density" : share ? "% of the group's cells" : "Cells", font };
            } else if (st.kind === "violin") {
                groups.forEach((g, i) => {
                    const c = colorOf(g, i);
                    const dens = g.density || (g.hist || []).map((v) => v); // no curve: the histogram's shape
                    const peak = Math.max(...dens, 0) || 1;
                    const half = dens.map((d) => (d / peak) * 0.42);
                    data.push({ type: "scatter", mode: "lines", fill: "toself", fillcolor: c + "55", line: { color: c, width: 1.2 },
                        x: half.map((w) => i - w).concat(half.slice().reverse().map((w) => i + w)),
                        y: centres.concat(centres.slice().reverse()), name: g.name, hoverinfo: "skip", showlegend: false });
                    data.push({ type: "scatter", mode: "markers", x: [i], y: [g.median], marker: { color: "#fff", size: 7, line: { color: c, width: 2 } },
                        hovertemplate: g.name + "<br>median %{y:.3g}<extra></extra>", showlegend: false });
                    data.push({ type: "scatter", mode: "lines", x: [i, i], y: [g.q1, g.q3], line: { color: "#344054", width: 3 }, hoverinfo: "skip", showlegend: false });
                });
                layout.xaxis = Object.assign(layout.xaxis, { tickmode: "array", tickvals: groups.map((_, i) => i), ticktext: groups.map((g) => g.name), zeroline: false });
                layout.yaxis.title = { text: f.name, font };
            } else {
                data = groups.map((g, i) => {
                    const c = colorOf(g, i);
                    return { type: "box", name: g.name, x: [g.name], q1: [g.q1], median: [g.median], q3: [g.q3], mean: [g.mean],
                        lowerfence: [(g.whiskers || [])[0]], upperfence: [(g.whiskers || [])[1]], marker: { color: c },
                        line: { color: c, width: 1.5 }, fillcolor: c + "44", boxmean: true, showlegend: false };
                });
                layout.yaxis.title = { text: f.name, font };
            }
            if (st.kind === "violin" || st.kind === "box") layout.height = 300;
            return { data, layout };
        }

        /** Every feature on one plot: a series per feature (and group) on a histogram or density, the
         *  features side by side on a violin or box plot, a group's boxes beside each other. */
        function combinedPanel(feats, Plotly) {
            const plot = h("div.sm-dvd-plot");
            const grouped = feats.some((f) => (f.groups || []).length > 1);
            const head = h("header.sm-dvd-panel-head", null, h("h3", null, feats.map((f) => f.name).join(", ")),
                h("span.sm-dvd-panel-sub", null, feats.length + " features on one plot" + (feats[0] && feats[0].layer ? " · " + feats[0].layer : "")));
            const rows = feats.flatMap((f) => (f.groups || []).map((g, i) => Object.assign({}, g, { name: grouped ? f.name + " · " + g.name : f.name,
                color: grouped ? colorOf(g, i) : FALLBACK[feats.indexOf(f) % FALLBACK.length] })));
            const node = h("section.sm-dvd-panel", null, head, plot, stats(rows));
            requestAnimationFrame(() => {
                if (!plot.isConnected) return;
                const { data, layout } = combinedFigure(feats, grouped);
                fitLegend(plot, layout, data);
                Plotly.newPlot(plot, data, layout, { displaylogo: false, displayModeBar: false, responsive: true });
            });
            return node;
        }

        function combinedFigure(feats, grouped) {
            const font = { family: "Inter, system-ui, sans-serif", size: 11, color: "#475467" };
            const axis = { gridcolor: "#eef0f4", zerolinecolor: "#e4e7ee", linecolor: "#d0d5dd", tickfont: font };
            const layout = { margin: { l: 52, r: 12, t: 8, b: 40 }, height: 340, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
                font, hovermode: "closest", legend: { orientation: "h", y: 1.12, x: 0, font },
                xaxis: Object.assign({}, axis), yaxis: Object.assign({}, axis) };
            const dashes = ["solid", "dash", "dot", "dashdot", "longdash", "longdashdot", "5px,3px", "2px,4px"];
            const data = [];
            if (st.kind === "hist" || st.kind === "density") {
                feats.forEach((f, fi) => {
                    const edges = f.edges || [];
                    const centres = edges.slice(0, -1).map((e, i) => (e + edges[i + 1]) / 2);
                    (f.groups || []).forEach((g, gi) => {
                        // Grouped: the group's colour, a line style per feature; else a colour per feature.
                        const c = grouped ? colorOf(g, gi) : FALLBACK[fi % FALLBACK.length];
                        const name = grouped ? f.name + " · " + g.name : f.name;
                        if (st.kind === "density") {
                            if (!g.density) return;
                            data.push({ type: "scatter", mode: "lines", x: centres, y: g.density, name,
                                line: { color: c, width: 2, shape: "spline", dash: grouped ? dashes[fi % dashes.length] : "solid" } });
                        } else {
                            const total = (g.hist || []).reduce((a, b) => a + b, 0) || 1;
                            data.push({ type: "scatter", mode: "lines", line: { color: c, width: 1.6, shape: "hv", dash: grouped ? dashes[fi % dashes.length] : "solid" },
                                x: centres, y: g.hist.map((v) => (v / total) * 100), name, fill: grouped ? "none" : "tozeroy", fillcolor: c + "22" });
                        }
                    });
                });
                layout.xaxis.title = { text: "Value", font };
                layout.yaxis.title = { text: st.kind === "density" ? "Density" : "% of the cells", font };
                layout.showlegend = true;
                return { data, layout };
            }
            // Violin and box: the features along x, the groups side by side within each.
            const nG = Math.max(...feats.map((f) => (f.groups || []).length), 1);
            const slot = 0.8 / nG;
            feats.forEach((f, fi) => {
                const edges = f.edges || [];
                const centres = edges.slice(0, -1).map((e, i) => (e + edges[i + 1]) / 2);
                (f.groups || []).forEach((g, gi) => {
                    const c = grouped ? colorOf(g, gi) : FALLBACK[fi % FALLBACK.length];
                    const x0 = fi - 0.4 + slot * (gi + 0.5);
                    const legend = grouped && fi === 0;
                    if (st.kind === "violin") {
                        const dens = g.density || g.hist || [];
                        const peak = Math.max(...dens, 0) || 1;
                        const half = dens.map((d) => (d / peak) * slot * 0.46);
                        data.push({ type: "scatter", mode: "lines", fill: "toself", fillcolor: c + "55", line: { color: c, width: 1.1 },
                            x: half.map((w) => x0 - w).concat(half.slice().reverse().map((w) => x0 + w)), y: centres.concat(centres.slice().reverse()),
                            name: g.name, legendgroup: g.name, showlegend: legend, hoverinfo: "skip" });
                        data.push({ type: "scatter", mode: "markers", x: [x0], y: [g.median], showlegend: false,
                            marker: { color: "#fff", size: 6, line: { color: c, width: 2 } }, hovertemplate: f.name + (grouped ? " · " + g.name : "") + "<br>median %{y:.3g}<extra></extra>" });
                    } else {
                        data.push({ type: "box", x: [x0], q1: [g.q1], median: [g.median], q3: [g.q3], mean: [g.mean],
                            lowerfence: [(g.whiskers || [])[0]], upperfence: [(g.whiskers || [])[1]], width: slot * 0.8,
                            marker: { color: c }, line: { color: c, width: 1.5 }, fillcolor: c + "44", boxmean: true,
                            name: grouped ? g.name : f.name, legendgroup: g.name, showlegend: legend });
                    }
                });
            });
            layout.xaxis = Object.assign(layout.xaxis, { tickmode: "array", tickvals: feats.map((_, i) => i), ticktext: feats.map((f) => f.name),
                zeroline: false, range: [-0.6, feats.length - 0.4] });
            layout.yaxis.title = { text: "Value", font };
            layout.showlegend = grouped;
            return { data, layout };
        }

        function stats(groups) {
            // Clustering's suggested names beside each group (ScimapUi.names), muted.
            const N = window.ScimapUi && window.ScimapUi.names;
            const by = last && last.group_by;
            const data = shared.dataId || "main";
            const nameOf = N && by && N.has(by, data) ? N.of(by, data) : null;
            const rows = groups.map((g, i) => h("tr", null,
                h("td.sm-dvd-g", null, h("span.sm-dvd-sw", { style: { background: colorOf(g, i) } }),
                    h("span", { title: String(g.name) }, short(g.name)),
                    nameOf && nameOf(g.name) ? N.tag(nameOf(g.name), { focusable: false }) : null),
                h("td", { title: exact(g.n) }, fmt(g.n)),
                h("td", null, num(g.mean)), h("td", null, num(g.median)), h("td", null, num(g.sd)),
                h("td", null, num(g.q1) + " – " + num(g.q3)), h("td", null, num(g.min) + " – " + num(g.max)),
                h("td.sm-muted", null, g.missing ? fmt(g.missing) : "")));
            // In its own scroller: a narrow card scrolls the table, not the page past the card.
            return h("div.sm-dvd-stats-wrap", null, h("table.sm-dvd-stats", null,
                h("thead", null, h("tr", null, ["Group", "Cells", "Mean", "Median", "SD", "Middle half", "Range", "No value"].map((t) => h("th", null, t)))),
                h("tbody", null, rows)));
        }

        start();
        return {
            destroy() {
                alive = false;
                off();
                if (window.Plotly) root.querySelectorAll(".sm-dvd-plot").forEach((d) => { try { window.Plotly.purge(d); } catch (_) { /* gone */ } });
                root.remove();
            },
            shown() { root.querySelectorAll(".sm-dvd-plot").forEach((d) => { if (window.Plotly && d.data) window.Plotly.Plots.resize(d); }); },
        };
    }

    return { mount };
})();
