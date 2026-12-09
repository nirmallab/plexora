// SCIMAP notebook: one finding of the QC review (ScimapQc), top to bottom in the order a scientist asks:
// what is it, how big, where, what do the cells look like, keep or exclude, and what that changes.
//
// The numbers come from the review's model (ScimapQcModel, overlap counted once); the evidence (distribution,
// tissue map, cell crops) from the review's routes, each loaded when its section is shown.
//
// ScimapQcFinding.render(api, finding) -> { node, update() }
window.ScimapQcFinding = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const M = () => window.ScimapQcModel;
    const NS = "http://www.w3.org/2000/svg";
    const MANY = 12;
    const WORST = 8;
    const HOW = [
        { value: "extreme", label: "Most extreme", tip: "The flagged cells furthest past the cut-off" },
        { value: "near", label: "Near the cut-off", tip: "The flagged cells closest to passing: where the rule is least sure" },
        { value: "random", label: "Random", tip: "Flagged cells picked at random: what a typical one looks like" },
    ];

    function svg(tag, attrs, text) {
        const node = document.createElementNS(NS, tag);
        Object.entries(attrs || {}).forEach(([k, v]) => { if (v !== null && v !== undefined) node.setAttribute(k, v); });
        if (text !== undefined) node.textContent = text;
        return node;
    }

    /** A measured value in few digits: 1,234 · 52.3 · 0.0412. */
    function num(v) {
        if (v === null || v === undefined || !Number.isFinite(v)) return "—";
        const a = Math.abs(v);
        if (a >= 1000) return n(Math.round(v));
        if (a >= 100) return v.toFixed(0);
        if (a >= 10) return v.toFixed(1);
        if (a >= 1) return v.toFixed(2);
        if (a === 0) return "0";
        return v.toPrecision(2);
    }

    function plural(k, word) { return k + " " + word + (k === 1 ? "" : "s"); }

    function section(key, title, ...children) {
        return h("section.sm-qr-sec", { "data-sec": key }, h("h3.sm-qr-sec-title", null, title), ...children);
    }

    /** A fold whose open state survives a page change (kept on the sheet's state). */
    function fold(api, key, summary, fallback, fill) {
        const open = api.fold(key, fallback);
        const node = h("details.sm-qr-fold", { open: open ? true : null }, h("summary", null, icon("chevR", "xs"), h("span", null, summary)));
        let drawn = false;
        const draw = () => { if (drawn) return; drawn = true; const body = fill(); if (body) node.append(body); };
        node.addEventListener("toggle", () => { api.setFold(key, node.open); if (node.open) draw(); });
        if (open) draw();
        return node;
    }

    // -- the distribution --------------------------------------------------------------------------------------

    function niceStep(span, count) {
        const raw = span / Math.max(1, count);
        const mag = Math.pow(10, Math.floor(Math.log10(raw)));
        const r = raw / mag;
        return (r >= 5 ? 10 : r >= 2 ? 5 : r >= 1 ? 2 : 1) * mag;
    }

    function ticks(lo, hi, log) {
        if (log) {
            const out = [];
            for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++) {
                [1, 2, 5].forEach((m) => { const v = m * Math.pow(10, e); if (v >= lo && v <= hi) out.push(v); });
            }
            return out.length > 7 ? out.filter((v) => Math.abs(Math.log10(v) % 1) < 1e-9) : out;
        }
        const step = niceStep(hi - lo, 5);
        const out = [];
        for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
        return out;
    }

    /** The measured value as a histogram: passed cells grey, flagged cells orange, the cut-off drawn. */
    function histogram(d, finding) {
        const edges = d.edges || [];
        if (edges.length < 2) return h("p.sm-qr-empty", null, "No value to draw for these cells.");
        const log = d.scale === "log";
        const tx = (v) => (log ? Math.log10(v) : v);
        const W = 600, H = 190, L = 44, R = 14, T = 14, B = 36;
        const x0 = tx(edges[0]), x1 = tx(edges[edges.length - 1]);
        const X = (v) => L + (W - L - R) * (tx(v) - x0) / ((x1 - x0) || 1);
        const top = Math.max(1, ...d.passed.map((p, i) => p + d.flagged[i]));
        const Y = (c) => T + (H - T - B) * (1 - c / top);
        const chart = svg("svg", { class: "sm-qr-hist", viewBox: "0 0 " + W + " " + H, role: "img",
            "aria-label": "Distribution of " + (d.axis || "the measured value") + ": " + n(d.n_flagged) + " of " + n(d.n) + " cells flagged" });
        const shade = (from, to) => {
            const a = Math.max(L, Math.min(W - R, X(from))), b = Math.max(L, Math.min(W - R, X(to)));
            if (b > a) chart.append(svg("rect", { class: "sm-qr-hist-zone", x: a, y: T, width: b - a, height: H - T - B }));
        };
        if (d.low !== null && d.low !== undefined && d.low > edges[0]) shade(edges[0], d.low);
        if (d.high !== null && d.high !== undefined && d.high < edges[edges.length - 1]) shade(d.high, edges[edges.length - 1]);
        // Relative to each image: the spread of the images' own cut-offs, as a band.
        [d.low_range, d.high_range].forEach((r) => {
            if (!r || r[0] === r[1]) return;
            const a = X(r[0]), b = X(r[1]);
            chart.append(svg("rect", { class: "sm-qr-hist-band", x: Math.min(a, b), y: T, width: Math.max(1, Math.abs(b - a)), height: H - T - B }));
        });
        for (let i = 0; i < d.passed.length; i++) {
            const a = X(edges[i]) + 0.5, w = Math.max(0.5, X(edges[i + 1]) - X(edges[i]) - 1);
            const p = d.passed[i], f = d.flagged[i];
            if (p) chart.append(svg("rect", { class: "sm-qr-hist-pass", x: a, y: Y(p), width: w, height: Y(0) - Y(p) }));
            if (f) chart.append(svg("rect", { class: "sm-qr-hist-flag", x: a, y: Y(p + f), width: w, height: Math.max(1.5, Y(p) - Y(p + f)) }));
        }
        chart.append(svg("line", { class: "sm-qr-hist-axis", x1: L, x2: W - R, y1: Y(0), y2: Y(0) }));
        // A rug under the axis: where the flagged cells are, however few (a bar of 3 cells among thousands is flat).
        for (let i = 0; i < d.flagged.length; i++) {
            if (!d.flagged[i]) continue;
            const a = X(edges[i]), w = Math.max(2, X(edges[i + 1]) - X(edges[i]) - 1);
            chart.append(svg("rect", { class: "sm-qr-hist-rug", x: a, y: Y(0) + 1, width: w, height: 4 }));
        }
        ticks(edges[0], edges[edges.length - 1], log).forEach((v) => {
            chart.append(svg("line", { class: "sm-qr-hist-tick", x1: X(v), x2: X(v), y1: Y(0) + 5, y2: Y(0) + 8 }),
                svg("text", { class: "sm-qr-hist-label", x: X(v), y: Y(0) + 18, "text-anchor": "middle" }, num(v)));
        });
        chart.append(svg("text", { class: "sm-qr-hist-label", x: L - 6, y: T + 4, "text-anchor": "end" }, n(top)),
            svg("text", { class: "sm-qr-hist-label", x: L - 6, y: Y(0), "text-anchor": "end" }, "0"));
        const cut = (v, side) => {
            if (v === null || v === undefined || v < edges[0] || v > edges[edges.length - 1]) return;
            chart.append(svg("line", { class: "sm-qr-hist-cut", x1: X(v), x2: X(v), y1: T - 4, y2: Y(0) }),
                svg("text", { class: "sm-qr-hist-cut-label", x: X(v) + (side === "low" ? -4 : 4), y: T + 6,
                    "text-anchor": side === "low" ? "end" : "start" }, "cut-off " + num(v)));
        };
        cut(d.low, "low");
        cut(d.high, "high");
        const axis = d.relative ? d.unit : (d.axis || "") + (log ? " (log scale)" : "");
        const missing = d.missing ? " · " + n(d.missing) + " cells with no value" : "";
        return h("figure.sm-qr-hist-fig", null, chart,
            h("figcaption.sm-qr-cap", null,
                h("span.sm-qr-key.is-flag"), "Flagged " + n(d.n_flagged), h("span.sm-qr-key.is-pass"), "Passed " + n(d.n - d.n_flagged),
                h("span.sm-qr-cap-axis", null, axis + missing)));
    }

    /** Images unlike the rest: each image's median of each measure, the ones left out lit. */
    function imageStrip(d) {
        const byName = {};
        (d.rows || []).forEach((r) => { if (r.median !== null && r.median !== undefined) (byName[r.name] = byName[r.name] || []).push(r); });
        const names = Object.keys(byName);
        if (!names.length) return h("p.sm-qr-empty", null, "No image medians were kept for this run.");
        const W = 600, L = 120, R = 14, row = 34;
        const chart = svg("svg", { class: "sm-qr-strip", viewBox: "0 0 " + W + " " + (row * names.length + 8), role: "img",
            "aria-label": "Each image's median, by measure" });
        names.forEach((name, k) => {
            const rows = byName[name];
            const vals = rows.map((r) => r.median);
            const lo = Math.min(...vals), hi = Math.max(...vals);
            const X = (v) => L + (W - L - R) * (hi > lo ? (v - lo) / (hi - lo) : 0.5);
            const y = 18 + k * row;
            chart.append(svg("text", { class: "sm-qr-hist-label", x: L - 10, y: y + 4, "text-anchor": "end" }, name),
                svg("line", { class: "sm-qr-hist-axis", x1: L, x2: W - R, y1: y, y2: y }));
            rows.forEach((r) => {
                const dot = svg("circle", { class: r.fail ? "sm-qr-strip-fail" : "sm-qr-strip-dot", cx: X(r.median), cy: y, r: r.fail ? 5 : 4 });
                dot.append(svg("title", null, r.image + ": " + num(r.median) + (r.fail ? " · unlike the rest" : "")));
                chart.append(dot);
            });
        });
        return h("figure.sm-qr-hist-fig", null, chart,
            h("figcaption.sm-qr-cap", null, h("span.sm-qr-key.is-flag"), "Unlike the rest", h("span.sm-qr-key.is-pass"), "Other images",
                h("span.sm-qr-cap-axis", null, "One dot per image, at its median")));
    }

    // -- the page ----------------------------------------------------------------------------------------------

    function render(api, f) {
        const S = api.S;
        const ledger = S.ledger;
        const isCycles = f.id === M().CYCLES;
        const imageNames = ledger.image_order || ledger.images || [];
        const many = imageNames.length > MANY;
        const single = imageNames.length <= 1;
        const totals = {};
        (S.imp.images || []).forEach((r) => { totals[r.image] = r.n; });
        const stats = () => S.imp.findings[f.id] || { flagged: 0, only: 0, added: 0, already: 0, images: {} };
        const ranked = () => imageNames.map((name) => {
            const k = stats().images[name] || 0;
            return { image: name, flagged: k, n: totals[name] || 0, share: totals[name] ? k / totals[name] : 0 };
        }).sort((a, b) => (b.share - a.share) || (b.flagged - a.flagged));
        let image = api.imageOf(f.id) || (ranked().find((r) => r.flagged) || ranked()[0] || {}).image || null;
        const changedIds = new Set(S.data.changed || []);
        const updaters = [];

        // -- head: the name, the numbers, where it stands
        const status = h("span.sm-qr-status");
        const none = !!(S.empty && S.empty.has(f.id));
        const paintStatus = () => {
            if (none) { status.className = "sm-qr-status is-none"; status.textContent = "Nothing flagged"; return; }
            const c = M().choice(S.decisions, f);
            const by = ((S.decisions[f.id] || {}).by === "suggestion") ? " (the suggestion)" : "";
            status.className = "sm-qr-status" + (c === "exclude" ? " is-out" : c === "keep" ? " is-kept" : " is-open");
            status.textContent = c === "exclude" ? "Excluded" + by : c === "keep" ? "Kept" + by : "Not reviewed";
        };
        updaters.push(paintStatus);
        const head = h("header.sm-qr-fhead", null,
            h("div.sm-qr-fhead-row", null, h("h2.sm-qr-ftitle", null, f.title), status),
            h("p.sm-qr-short", null, f.short || ""),
            changedIds.has(f.id) ? h("p.sm-qr-changed", { role: "note" }, icon("info", "xs"),
                "The flags changed since your last review, so this finding is asked again.") : null);

        // -- how much
        const tile = (label, value, sub) => h("div.sm-qr-tile", null, h("span.sm-qr-tile-label", null, label),
            h("strong.sm-qr-tile-value", null, value), sub ? h("span.sm-qr-tile-sub", null, sub) : null);
        const tiles = h("div.sm-qr-tiles");
        const paintTiles = () => {
            const s = stats();
            const withFlags = Object.keys(s.images).filter((k) => s.images[k]).length;
            tiles.textContent = "";
            tiles.append(...[
                tile("Flagged", n(s.flagged), "cells"),
                tile("Share", api.share(s.flagged, S.imp.n), "of all cells"),
                single ? null : tile(f.unit === "images" ? "Images left out" : "Images", withFlags + " of " + imageNames.length,
                    f.unit === "images" ? "whole images" : "with flagged cells"),
                tile("Only this finding", n(s.only), s.flagged ? api.share(s.only, s.flagged) + " of these cells have no other flag" : null),
            ].filter(Boolean));
        };
        paintTiles();

        const dist = h("div.sm-qr-dist");
        const scopeKey = "scope:" + f.id;
        let scope = single ? "image" : api.fold(scopeKey, "all");
        const scopeControl = single || !f.measure || f.measure.kind === "images" ? null : window.ScimapUi.segmented({
            label: "Images in the distribution", value: scope, className: "sm-qr-scope",
            choices: [{ value: "all", label: "All images", tip: "Every image, each relative to its own median: the cut-offs are per image" },
                { value: "image", label: "This image", tip: "The image on the map, in its own units, with its own cut-off" }],
            onChange: (v) => { scope = v; api.setFold(scopeKey, v); drawDist(); },
        });
        let distAsk = 0;
        function drawDist() {
            if (isCycles || !f.measure) return;
            const ask = ++distAsk;
            dist.textContent = "";
            dist.append(h("div.sm-qr-wait", null, h("span.sm-qr-spin", { "aria-hidden": "true" }), "Reading the values…"));
            const which = f.measure.kind === "images" ? null : scope === "image" ? image : null;
            api.distribution(f.id, which).then((d) => {
                if (ask !== distAsk) return;
                dist.textContent = "";
                if (!d) { dist.append(h("p.sm-qr-empty", null, "This finding has no single measured value to draw.")); return; }
                dist.append(d.kind === "images" ? imageStrip(d) : histogram(d, f));
                if (d.relative) dist.append(h("p.sm-qr-note", null, "Pooled across images, each cell is placed relative to its own image's median, "
                    + "because every image has its own cut-off. The dashed line is the median cut-off; the band, the range across images."));
                else if (scope === "image" && !single) dist.append(h("p.sm-qr-note", null, "Image " + d.image + ", in its own units."));
            }).catch((err) => {
                if (ask !== distAsk) return;
                dist.textContent = "";
                dist.append(h("p.sm-qr-empty", { role: "alert" }, (err && err.message) || "The values could not be read."));
            });
        }

        let cycleNode = null, cyc = null, cycTimer = 0;
        function cyclePanel() {
            const panel = ledger.cycles && ledger.cycles.panel;
            if (!panel || !window.ScimapCells || !window.ScimapCells.cyclePanel) return null;
            cyc = { info: panel, through: M().throughOf(ledger, S.decisions), on: true, out: new Set(M().outOf(ledger, S.decisions)),
                imageColumn: S.data.image_column, listeners: [] };
            return window.ScimapCells.cyclePanel(cyc, api.ctx(), () => {
                clearTimeout(cycTimer);
                cycTimer = setTimeout(() => {
                    const made = S.decisions[f.id] || {};
                    const out = Array.from(cyc.out).sort();
                    const same = Number(made.through) === cyc.through && JSON.stringify((made.out || []).slice().sort()) === JSON.stringify(out);
                    if (!same) api.decide(f.id, { through: cyc.through, out });
                }, 260);
            });
        }
        if (isCycles) {
            cycleNode = cyclePanel();
            updaters.push(() => {
                if (!cyc) return;
                const through = M().throughOf(ledger, S.decisions);
                const out = M().outOf(ledger, S.decisions).slice().sort();
                if (through !== cyc.through || JSON.stringify(out) !== JSON.stringify(Array.from(cyc.out).sort())) {
                    const fresh = cyclePanel();
                    if (fresh && cycleNode) cycleNode.replaceWith(fresh);
                    cycleNode = fresh;
                    drawMap();
                }
            });
        }

        const howMuch = section("how", "How much",
            tiles,
            isCycles ? (cycleNode || h("p.sm-qr-empty", null, "The cycle tables were not kept for this run."))
                : f.measure ? h("div.sm-qr-dist-wrap", null, scopeControl ? h("div.sm-qr-dist-tools", null, scopeControl.node) : null, dist) : null,
            isCycles ? h("p.sm-qr-note", null, "Pick the last cycle to keep: cells whose nucleus is gone before it are flagged, "
                + "and markers imaged after it are dropped. Images left out whole lose every cell.") : null);
        updaters.push(paintTiles);

        // -- where
        const mapImg = h("img.sm-qr-map-img", { alt: "", decoding: "async" });
        const mapName = h("span.sm-qr-map-name");
        const mapCount = h("span.sm-qr-map-count");
        function drawMap() {
            if (!image) return;
            mapImg.src = api.mapUrl(f.id, image, 560);
            mapImg.alt = "Cells of " + image + ", " + f.title.toLowerCase() + " lit in orange";
            const k = stats().images[image] || 0;
            mapName.textContent = image;
            mapCount.textContent = n(k) + " of " + n(totals[image] || 0) + " cells · " + api.share(k, totals[image] || 0);
        }
        const map = h("figure.sm-qr-map", null,
            h("button.sm-qr-map-btn", { type: "button", "data-tooltip": "View in tissue", "aria-label": "View in tissue",
                onclick: () => api.viewInTissue(f.id, image) }, mapImg),
            h("figcaption.sm-qr-cap", null, h("span.sm-qr-key.is-flag"), "Flagged", h("span.sm-qr-key.is-dim"), "Every other cell",
                h("span.sm-spacer"), mapName, mapCount));
        const list = h("div.sm-qr-images", { role: "list" });
        function pick(name) {
            image = name;
            api.setImage(f.id, name);
            drawMap();
            paintList();
            if (scope === "image") drawDist();
            gallery.reload();
        }
        function imageRow(r, thumb) {
            const on = r.image === image;
            return h("button.sm-qr-image" + (on ? ".is-on" : "") + (thumb ? ".has-thumb" : ""), { type: "button", role: "listitem",
                "aria-current": on ? "true" : null, onclick: () => pick(r.image), title: r.image },
            thumb ? h("img.sm-qr-image-thumb", { src: api.mapUrl(f.id, r.image, 120), alt: "", loading: "lazy", decoding: "async" }) : null,
            h("span.sm-qr-image-name", null, r.image),
            h("span.sm-qr-image-bar", { "aria-hidden": "true" }, h("span", { style: { width: Math.min(100, 100 * r.share / Math.max(1e-9, ranked()[0].share || 1)).toFixed(1) + "%" } })),
            h("span.sm-qr-image-n", null, n(r.flagged) + " · " + api.share(r.flagged, r.n)));
        }
        function spread(rows) {
            const bands = [["none", (s) => s === 0], ["under 0.5%", (s) => s > 0 && s < 0.005], ["0.5–2%", (s) => s >= 0.005 && s < 0.02],
                ["2–10%", (s) => s >= 0.02 && s < 0.1], ["above 10%", (s) => s >= 0.1]];
            const counts = bands.map(([label, test]) => [label, rows.filter((r) => test(r.share)).length]).filter(([, k]) => k);
            const most = counts.slice().sort((a, b) => b[1] - a[1])[0];
            const rest = counts.filter((c) => c !== most).map(([label, k]) => k + " " + label);
            return "Most images " + (most[0] === "none" ? "have none" : most[0]) + (rest.length ? " · " + rest.join(" · ") : "");
        }
        function allImages() {
            const box = h("div.sm-qr-all");
            const filter = h("input.sm-qr-filter", { type: "search", placeholder: "Filter images", "aria-label": "Filter images" });
            const samples = S.data.samples || [];
            const by = samples.length ? h("select.sm-qr-select", { "aria-label": "Group by" },
                h("option", { value: "" }, "No grouping"), samples.map((s) => h("option", { value: s.column }, "Group by " + s.column))) : null;
            if (by) by.value = api.fold("groupBy", "");
            const rows = h("div.sm-qr-images", { role: "list" });
            const draw = () => {
                const q = filter.value.trim().toLowerCase();
                const mine = ranked().filter((r) => !q || r.image.toLowerCase().includes(q));
                rows.textContent = "";
                const column = by && by.value ? samples.find((s) => s.column === by.value) : null;
                if (!column) { mine.forEach((r) => rows.append(imageRow(r, false))); return; }
                const groups = new Map();
                mine.forEach((r) => {
                    const g = column.values[r.image] || "(none)";
                    if (!groups.has(g)) groups.set(g, []);
                    groups.get(g).push(r);
                });
                Array.from(groups.entries()).sort((a, b) => String(a[0]).localeCompare(String(b[0]), undefined, { numeric: true })).forEach(([g, rs]) => {
                    const k = rs.reduce((s, r) => s + r.flagged, 0), t = rs.reduce((s, r) => s + r.n, 0);
                    rows.append(h("div.sm-qr-group-head", null, h("strong", null, g), h("span", null, n(k) + " of " + n(t) + " · " + api.share(k, t))));
                    rs.forEach((r) => rows.append(imageRow(r, false)));
                });
            };
            filter.addEventListener("input", draw);
            if (by) by.addEventListener("change", () => { api.setFold("groupBy", by.value); draw(); });
            draw();
            box.append(h("div.sm-qr-all-tools", null, filter, by), rows);
            updaters.push(draw);
            return box;
        }
        function paintList() {
            list.textContent = "";
            const rows = ranked();
            if (many) {
                rows.slice(0, WORST).forEach((r) => list.append(imageRow(r, false)));
            } else {
                rows.forEach((r) => list.append(imageRow(r, true)));
            }
        }
        const where = single
            ? section("where", "Where", map)
            : section("where", "Where",
                h("div.sm-qr-where", null, map, h("div.sm-qr-where-side", null,
                    h("p.sm-qr-sub", null, many ? "The " + WORST + " images with the largest share, worst first" : "Every image, worst first"),
                    list,
                    many ? h("p.sm-qr-spread", null, spread(ranked())) : null,
                    many ? fold(api, "all:" + f.id, "All " + imageNames.length + " images", false, allImages) : null)));
        updaters.push(() => { paintList(); drawMap(); });

        // -- look at the cells
        const gallery = (function () {
            const box = h("div.sm-qr-gallery");
            const ask = { n: 0 };
            let how = api.fold("how", "extreme");
            let shown = false;
            const control = window.ScimapUi.segmented({ label: "Which cells", value: how, className: "sm-qr-how",
                choices: HOW, onChange: (v) => { how = v; api.setFold("how", v); load(); } });
            const grid = h("div.sm-qr-tiles-grid");
            const said = h("p.sm-qr-note");
            function load() {
                if (!shown) return;
                const mine = ++ask.n;
                grid.textContent = "";
                said.textContent = "";
                grid.append(h("div.sm-qr-wait", null, h("span.sm-qr-spin", { "aria-hidden": "true" }), "Cutting the cells out of the image…"));
                const channels = api.fold("channels", null);
                api.examples({ finding: f.id, image, how, channels }).then((a) => {
                    if (mine !== ask.n) return;
                    grid.textContent = "";
                    if (a.none) {
                        grid.append(h("div.sm-qr-none", null, h("p", null, a.none),
                            a.link && window.ScimapWorkflow ? button("Link an image", { class: "sm-btn-sm", icon: "image",
                                onclick: () => window.ScimapWorkflow.linkImage(api.ws, a.project || null) }) : null));
                        return;
                    }
                    const flaggedTiles = (a.tiles || []).filter((t) => t.flagged);
                    const passed = (a.tiles || []).filter((t) => !t.flagged);
                    const tileNode = (t) => h("figure.sm-qr-cell" + (t.flagged ? ".is-flag" : ".is-pass"), null,
                        h("img", { src: t.src, alt: (t.flagged ? "Flagged" : "Passed") + " cell " + t.cell, width: 148, height: 148 }),
                        h("figcaption", null, t.value !== null && t.value !== undefined ? num(t.value) : (t.flagged ? "Flagged" : "Passed")));
                    grid.append(h("div.sm-qr-cells-group", null, h("span.sm-qr-cells-label", null, "Flagged"), flaggedTiles.map(tileNode)));
                    if (passed.length) grid.append(h("div.sm-qr-cells-group.is-pass", null, h("span.sm-qr-cells-label", null, "Passed, for comparison"), passed.map(tileNode)));
                    said.textContent = "Image " + a.image + (a.channels && a.channels.length ? " · " + a.channels.join(", ") : "")
                        + ". The cell's outline is drawn on each crop.";
                }).catch((err) => {
                    if (mine !== ask.n) return;
                    grid.textContent = "";
                    grid.append(h("p.sm-qr-empty", { role: "alert" }, (err && err.message) || "The cells could not be cut out."));
                });
            }
            box.append(h("div.sm-qr-gallery-tools", null, control.node, h("span.sm-spacer"),
                button("View in tissue", { class: "sm-btn-sm", icon: "external", onclick: () => api.viewInTissue(f.id, image) })), grid, said);
            const node = isCycles && !image ? null : fold(api, "cells:" + f.id, "Look at the cells", false, () => { shown = true; load(); return box; });
            return { node, reload: () => load() };
        })();

        // -- decision
        const options = [["exclude", "Exclude", "minus"], ["keep", "Keep", "check"]];
        const buttons = options.map(([value, label, glyph]) => h("button.sm-qr-choice.is-" + value, { type: "button", role: "radio",
            onclick: () => api.decide(f.id, Object.assign({ choice: value },
                isCycles && value === "exclude" && (S.decisions[f.id] || {}).through === undefined ? { through: M().throughOf(ledger, S.decisions) } : {})) },
        icon(glyph, "xs"), h("span", null, label)));
        const group = h("div.sm-qr-choices", { role: "radiogroup", "aria-label": "Decision on " + f.title }, buttons);
        const suggestion = h("p.sm-qr-suggest");
        const paintDecision = () => {
            const c = M().choice(S.decisions, f);
            buttons.forEach((b, i) => { const on = options[i][0] === c; b.setAttribute("aria-checked", String(on)); b.classList.toggle("is-on", on); });
            suggestion.textContent = "";
            const what = isCycles && f.suggest === "exclude" ? "exclude, keeping cycles through " + ledger.cycles.suggest_through : f.suggest || "keep";
            suggestion.append(h("strong", null, "Suggested: " + what + ". "), f.suggest_why || "");
            if (!c) suggestion.append(" ", h("button.sm-qr-link", { type: "button", onclick: () => api.decide(f.id, { choice: f.suggest || "keep" }) },
                "Use the suggestion"));
        };
        updaters.push(paintDecision);
        const refine = !isCycles && f.unit !== "images" && !single ? fold(api, "refine:" + f.id, "Refine: except in some images", false, () => {
            const box = h("div.sm-qr-refine");
            const draw = () => {
                box.textContent = "";
                const except = new Set(((S.decisions[f.id] || {}).except || []).map(String));
                box.append(h("p.sm-qr-note", null, "Cells in the images ticked here stay in, even when this finding is excluded."));
                const rows = ranked().filter((r) => r.flagged);
                box.append(h("div.sm-qr-refine-list", null, rows.map((r) => {
                    const tick = h("input", { type: "checkbox", checked: except.has(r.image), "aria-label": "Keep these cells in " + r.image,
                        onchange: () => {
                            const next = new Set(((S.decisions[f.id] || {}).except || []).map(String));
                            if (tick.checked) next.add(r.image); else next.delete(r.image);
                            api.decide(f.id, { except: next.size ? Array.from(next).sort() : null });
                        } });
                    return h("label.sm-qr-refine-row", { title: r.image }, tick, h("span", null, r.image), h("span.sm-muted", null, n(r.flagged)));
                })));
            };
            draw();
            updaters.push(draw);
            return box;
        }) : null;
        const impactLine = h("p.sm-qr-impact", { "aria-live": "polite" });
        const paintImpact = () => {
            const s = stats();
            const c = M().choice(S.decisions, f);
            impactLine.textContent = "";
            if (!s.flagged) { impactLine.textContent = "No cell carries this flag."; return; }
            const already = s.already ? " (" + n(s.already) + " already excluded by other findings)" : "";
            if (c === "exclude") impactLine.append(icon("minus", "xs"), "Excluding these takes ", h("strong", null, n(s.added) + " cells"),
                " out of the total" + already + ".");
            else impactLine.append(icon("info", "xs"), "Excluding these would take ", h("strong", null, n(s.added) + " more cells"),
                " out" + already + ".");
            const except = (S.decisions[f.id] || {}).except || [];
            if (except.length) impactLine.append(" Kept in " + plural(except.length, "image") + ".");
        };
        updaters.push(paintImpact);
        const decision = none ? section("decide", "Decision",
            h("p.sm-qr-note", null, "No cell carries this flag in this run, so there is nothing to decide: it keeps every cell."))
            : section("decide", "Decision",
            h("div.sm-qr-decide", null, group, suggestion),
            f.other ? h("p.sm-qr-other", null, icon("info", "xs"), h("span", null, h("strong", null, "What else it could be: "), f.other)) : null,
            impactLine, refine);

        // -- what it is, folded
        const facts = [["What it is", f.what], ["The rule", f.rule], ["Usual cause", f.cause]].filter(([, v]) => v);
        const about = facts.length ? fold(api, "about", "Why these cells were flagged", false,
            () => h("dl.sm-qr-facts", null, facts.map(([k, v]) => [h("dt", null, k), h("dd", null, v)]))) : null;

        // -- previous / next
        const nb = api.neighbors(f.id);
        const label = (id) => (id === "overview" ? "Overview" : id === "summary" ? "Summary" : api.title(id));
        const nav = h("nav.sm-qr-nav", { "aria-label": "Findings" },
            button(label(nb.prev), { class: "sm-btn-sm", icon: "chevL", onclick: () => api.go(nb.prev) }),
            h("span.sm-spacer"),
            h("button.sm-btn.sm-btn-sm.sm-qr-next", { type: "button", onclick: () => api.go(nb.next) }, h("span", null, label(nb.next)), icon("chevR", "xs")));

        // A finding that flags no cell: no map or cells to look at, only the numbers that show none crossed the cut-off.
        const node = h("article.sm-qr-finding", { "data-finding": f.id }, head, about, howMuch,
            none ? null : where, none ? null : gallery.node, decision, nav);
        updaters.forEach((u) => u());
        drawDist();
        return { node, update: () => updaters.forEach((u) => u()) };
    }

    return { render, histogram, num };
})();
