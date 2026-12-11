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

    // -- a cut-off that moves: what a value on the drawn axis means in the step's own setting, and back

    const MOVE_LIMITS = { mads: [0.5, 50], neighbors: [1, 1000] };

    /** The cut-off a value on the axis stands for: MADs (k) or the fewest neighbors. */
    function settingAt(move, side, v) {
        if (move.kind === "neighbors") return Math.max(1, Math.round(v));
        if (move.axis === "mads") return Math.abs(v);
        const c = move.center;
        if (!c || !c.dev) return null;
        const scaled = c.log ? Math.log1p(Math.max(v, 0)) : v;
        return (side === "low" ? c.median - scaled : scaled - c.median) / c.dev;
    }

    /** Where a setting puts the cut-off on the axis: `{low, high}`. */
    function cutsAt(move, value) {
        const side = move.side;
        if (move.kind === "neighbors") return { low: value, high: null };
        if (move.axis === "mads") return { low: side === "high" ? null : -value, high: side === "low" ? null : value };
        const c = move.center;
        const inv = (t) => (c.log ? Math.expm1(t) : t);
        return { low: side === "high" ? null : inv(c.median - value * c.dev), high: side === "low" ? null : inv(c.median + value * c.dev) };
    }

    /** Cells the fine histogram puts past the cut-offs (bins split where a cut-off falls), plus those with no value. */
    function countPast(move, cuts) {
        const f = move.fine || {};
        const counts = f.counts || [];
        if (!counts.length) return move.always || 0;
        const step = (f.hi - f.lo) / counts.length;
        const t = (v) => (f.log ? Math.log10(Math.max(v, 1e-12)) : v);
        const below = (c) => {
            let k = 0;
            for (let i = 0; i < counts.length; i++) {
                const a = f.lo + i * step, b = a + step;
                if (b <= c) k += counts[i];
                else if (a < c) k += counts[i] * (c - a) / step;
            }
            return k;
        };
        let k = move.always || 0;
        const total = counts.reduce((x, y) => x + y, 0);
        // "Fewer than N neighbors" on whole numbers: every cell under N - 0.5.
        if (cuts.low !== null && cuts.low !== undefined) k += below(t(move.kind === "neighbors" ? cuts.low - 0.5 : cuts.low));
        if (cuts.high !== null && cuts.high !== undefined) k += total - below(t(cuts.high));
        return Math.round(k);
    }

    function settingWords(move, value) {
        return move.kind === "neighbors" ? "fewer than " + value + " neighbor" + (value === 1 ? "" : "s") : value.toFixed(1) + " MADs";
    }

    /** The measured value as a histogram: passed cells grey, flagged cells orange, the cut-off drawn. With
     *  `opts.onPick` and a cut-off that moves (`d.move`), the cut-off can be dragged (or moved with the arrow keys);
     *  the count it would flag follows, and letting go offers the change. */
    function histogram(d, finding, opts) {
        const edges = d.edges || [];
        if (edges.length < 2) return h("p.sm-qr-empty", null, "No value to draw for these cells.");
        const log = d.scale === "log";
        const tx = (v) => (log ? Math.log10(v) : v);
        const W = 960, H = 230, L = 48, R = 16, T = 16, B = 36;
        const movable = !!(opts && opts.onPick && d.move && (d.move.kind === "neighbors" || d.move.axis === "mads" || d.move.center));
        let x0 = tx(edges[0]), x1 = tx(edges[edges.length - 1]);
        if (movable) {
            // Room for the cut-off itself (a check that flags nothing has its line past every cell) and a little beyond.
            const span = (x1 - x0) || 1;
            [d.low, d.high].forEach((v) => {
                if (v === null || v === undefined || (log && v <= 0)) return;
                x0 = Math.min(x0, tx(v) - span * 0.06);
                x1 = Math.max(x1, tx(v) + span * 0.06);
            });
        }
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
        const inside = (v) => v !== null && v !== undefined && (!log || v > 0) && tx(v) >= x0 && tx(v) <= x1;
        const cutLabels = [];
        const cut = (v, side) => {
            if (!inside(v)) return;
            // The label beside the line, inside the chart, under the handle when the line moves.
            const x = X(v);
            const left = side === "low" ? x - 8 > L + 70 : x + 8 > W - R - 70;
            const label = svg("text", { class: "sm-qr-hist-cut-label", x: left ? x - 8 : x + 8, y: T + (movable ? 26 : 6),
                "text-anchor": left ? "end" : "start" }, "cut-off " + num(v));
            label.qrValue = v;
            cutLabels.push(label);
            chart.append(svg("line", { class: "sm-qr-hist-cut", x1: x, x2: x, y1: T - 4, y2: Y(0) }), label);
        };
        cut(d.low, "low");
        cut(d.high, "high");
        const axis = d.relative ? d.unit : (d.axis || "") + (log ? " (log scale)" : "");
        const missing = d.missing ? " · " + n(d.missing) + " cells with no value" : "";
        const fig = h("figure.sm-qr-hist-fig", null, chart,
            h("figcaption.sm-qr-cap", null,
                h("span.sm-qr-key.is-flag"), "Flagged " + n(d.n_flagged), h("span.sm-qr-key.is-pass"), "Passed " + n(d.n - d.n_flagged),
                h("span.sm-qr-cap-axis", null, axis + missing)));
        if (!movable) return fig;

        // -- the cut-off as a handle
        const move = d.move;
        const [lo, hi] = MOVE_LIMITS[move.kind === "neighbors" ? "neighbors" : "mads"];
        const clamp = (v) => Math.min(hi, Math.max(lo, v));
        const round = (v) => (move.kind === "neighbors" ? Math.round(v) : Math.round(v * 10) / 10);
        const fromX = (sx) => { const t = x0 + (sx - L) * (x1 - x0) / (W - L - R); return log ? Math.pow(10, t) : t; };
        const side = move.side === "high" ? "high" : "low";
        let grabbed = side;
        let value = move.value;
        // A moved cut-off recolors the bars themselves: one bar per bin over the run's, orange past the new line, grey
        // short of it, the color easing across as the line moves (CSS); the run's own bars fade out underneath.
        const live = [];
        const liveLayer = svg("g", { class: "sm-qr-hist-live" });
        for (let i = 0; i < d.passed.length; i++) {
            const c = d.passed[i] + d.flagged[i];
            if (!c) continue;
            const a = X(edges[i]) + 0.5, w = Math.max(0.5, X(edges[i + 1]) - X(edges[i]) - 1);
            const mid = log ? Math.sqrt(edges[i] * edges[i + 1]) : (edges[i] + edges[i + 1]) / 2;
            const rect = svg("rect", { class: "sm-qr-hist-bin", x: a, y: Y(c), width: w, height: Y(0) - Y(c) });
            live.push({ rect, mid });
            liveLayer.append(rect);
        }
        chart.insertBefore(liveLayer, chart.querySelector(".sm-qr-hist-axis"));
        const zoneLayer = svg("g");
        chart.insertBefore(zoneLayer, liveLayer);
        const layer = svg("g", { class: "sm-qr-move" });
        chart.append(layer);
        function paint() {
            layer.textContent = "";
            zoneLayer.textContent = "";
            const cuts = cutsAt(move, value);
            const moved = value !== move.value;
            chart.classList.toggle("is-moved", moved);
            const lowAt = cuts.low === null || cuts.low === undefined ? null : move.kind === "neighbors" ? cuts.low - 0.5 : cuts.low;
            const highAt = cuts.high === null || cuts.high === undefined ? null : cuts.high;
            live.forEach((b) => b.rect.classList.toggle("is-flag", (lowAt !== null && b.mid < lowAt) || (highAt !== null && b.mid > highAt)));
            cutLabels.forEach((t) => { t.textContent = (moved ? "now " : "cut-off ") + num(t.qrValue); });
            [["low", cuts.low], ["high", cuts.high]].forEach(([which, v]) => {
                if (!inside(v)) return;
                const x = X(v);
                if (moved) {
                    const a = which === "low" ? L : x, b = which === "low" ? x : W - R;
                    if (b > a) zoneLayer.append(svg("rect", { class: "sm-qr-move-zone", x: a, y: T, width: b - a, height: Y(0) - T }));
                }
                layer.append(svg("line", { class: "sm-qr-move-line" + (moved ? " is-moved" : ""), x1: x, x2: x, y1: T - 6, y2: Y(0) }),
                    svg("rect", { class: "sm-qr-move-knob", x: x - 7, y: T - 12, width: 14, height: 20, rx: 4 }),
                    svg("line", { class: "sm-qr-move-grip", x1: x - 2, x2: x - 2, y1: T - 7, y2: T + 3 }),
                    svg("line", { class: "sm-qr-move-grip", x1: x + 2, x2: x + 2, y1: T - 7, y2: T + 3 }),
                    svg("rect", { class: "sm-qr-move-hit", "data-side": which, x: x - 10, y: T - 14, width: 20, height: Y(0) - T + 14 }));
                if (moved) {
                    const left = which === "low" ? x - 12 > L + 80 : x + 12 > W - R - 80;
                    layer.append(svg("text", { class: "sm-qr-move-label", x: left ? x - 12 : x + 12, y: T + 46,
                        "text-anchor": left ? "end" : "start" }, "new " + num(v)));
                }
            });
            chart.setAttribute("aria-valuenow", String(value));
            chart.setAttribute("aria-valuetext", settingWords(move, value) + ", about " + n(countPast(move, cuts)) + " cells flagged");
            if (opts.onPreview) opts.onPreview(value, countPast(move, cuts), moved);
        }
        const toLocal = (e) => { const box = chart.getBoundingClientRect(); return (e.clientX - box.left) * (W / box.width); };
        let dragging = false;
        function pickAt(e) {
            const v = settingAt(move, grabbed, fromX(toLocal(e)));
            if (v === null || !Number.isFinite(v)) return;
            value = clamp(round(v));
            paint();
        }
        chart.classList.add("is-movable");
        chart.setAttribute("tabindex", "0");
        chart.setAttribute("role", "slider");
        chart.setAttribute("aria-label", "Cut-off of " + (finding.title || "this finding") + ": drag it, or use the arrow keys");
        chart.setAttribute("aria-valuemin", String(lo));
        chart.setAttribute("aria-valuemax", String(hi));
        chart.addEventListener("pointerdown", (e) => {
            if (e.button !== 0) return;
            const near = e.target && e.target.classList && e.target.classList.contains("sm-qr-move-hit");
            if (!near) return;
            grabbed = e.target.getAttribute("data-side") || side;
            dragging = true;
            chart.setPointerCapture(e.pointerId);
            chart.classList.add("is-dragging");
            pickAt(e);
        });
        chart.addEventListener("pointermove", (e) => { if (dragging) pickAt(e); });
        const end = () => {
            if (!dragging) return;
            dragging = false;
            chart.classList.remove("is-dragging");
            opts.onPick(value);
        };
        chart.addEventListener("pointerup", end);
        chart.addEventListener("pointercancel", end);
        chart.addEventListener("keydown", (e) => {
            const step = move.kind === "neighbors" ? 1 : (e.shiftKey ? 1 : 0.1);
            // Right moves the line right: on the low side that is a stricter cut-off (fewer MADs).
            const dir = e.key === "ArrowRight" || e.key === "ArrowUp" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : 0;
            if (dir) {
                e.preventDefault();
                const towardsCells = move.kind === "neighbors" ? dir : (side === "low" ? -dir : dir);
                value = clamp(round(value + towardsCells * step));
                paint();
                opts.onPick(value);
            }
        });
        fig.reset = () => { value = move.value; paint(); };
        // Escape on a moved cut-off puts it back (the sheet asks before it closes: ScimapQc's onEscape).
        chart.qrCancel = () => { if (value === move.value) return false; fig.reset(); return true; };
        paint();
        return fig;
    }

    /** The Tissue fragments finding's size: a part of the tissue under it is a fragment (the flags counted again). */
    function fragmentSize(api, f) {
        if (f.id !== "fragments" || !api.under) return null;
        const u = api.under();
        const size = h("input.sm-qr-pieces-n", { type: "number", min: u.limits[0], max: u.limits[1], step: 1, value: u.value,
            "aria-label": "Fragment size, in cells",
            onchange: (e) => {
                const v = parseInt(e.currentTarget.value, 10);
                if (Number.isFinite(v) && v !== u.value) api.setUnder(v);
            } });
        return h("label.sm-qr-pieces-frag", null, h("span", null, "A fragment is a part of the tissue under "), size, h("span", null, " cells"));
    }

    /** Round axis ticks over [lo, hi]: about `k` of them at 1, 2 or 5 times a power of ten. */
    function ticks(lo, hi, k) {
        const span = hi - lo;
        if (!(span > 0)) return [lo];
        const raw = span / Math.max(1, k);
        const p = Math.pow(10, Math.floor(Math.log10(raw)));
        const step = [1, 2, 5, 10].map((m) => m * p).find((m) => m >= raw) || raw;
        const out = [];
        for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
        return out;
    }

    /** Images unlike the rest, in numbers: the reason first, one sentence per image and measure that failed; then
     *  one panel per measure, every image a dot at its median on the measure's own axis, the other images' range
     *  shaded with their median marked, and each image unlike the rest named with how far off it is. */
    function imageStrip(d) {
        const rows = (d.rows || []).filter((r) => r.median !== null && r.median !== undefined && Number.isFinite(r.median));
        if (!rows.length) return h("p.sm-qr-empty", null, "No image medians were kept for this run.");
        const measures = (d.measures && d.measures.length ? d.measures : Array.from(new Set(rows.map((r) => r.name)))
            .map((name) => ({ name, title: name, what: "median " + name, side: "both" })));
        const ratio = (v, c) => (c ? v / c : null);
        const times = (x) => (x === null ? "" : x >= 0.995 && x <= 1.005 ? "about the same as" : (x < 1 ? x.toFixed(2) : x.toFixed(x >= 10 ? 0 : 1)) + "×");

        // -- why, in words
        const reasons = [];
        measures.forEach((m) => rows.filter((r) => r.name === m.name && r.fail).forEach((r) => {
            const has = m.center !== null && m.center !== undefined;
            const outside = has && m.low !== m.high && (r.median < m.low || r.median > m.high);
            let text = ": " + m.what + " " + num(r.median);
            if (has) text += ", " + times(ratio(r.median, m.center)) + " the other images' median (" + num(m.center) + ")";
            if (outside) text += ", outside their range of " + num(m.low) + "–" + num(m.high);
            reasons.push(h("li", null, h("strong", null, r.image), text + "."));
        }));
        const why = reasons.length ? h("div.sm-qr-why", null, h("strong", null, reasons.length === 1 ? "Why it was flagged" : "Why they were flagged"),
            h("ul", null, reasons),
            d.mads ? h("p.sm-muted", null, "An image is flagged when its median is more than " + d.mads + " MADs from the other images' medians"
                + " (below them only, for a stain or a count).") : null) : null;

        // -- one panel per measure
        const W = 960, L = 16, R = 16;
        const panels = measures.map((m) => {
            const mine = rows.filter((r) => r.name === m.name);
            if (!mine.length) return null;
            const vals = mine.map((r) => r.median).concat([m.low, m.high].filter((v) => v !== null && v !== undefined));
            let lo = Math.min(...vals), hi = Math.max(...vals);
            const pad = (hi - lo || Math.abs(hi) || 1) * 0.08;
            lo -= pad; hi += pad;
            const X = (v) => L + (W - L - R) * (v - lo) / (hi - lo);
            const flagged = mine.filter((r) => r.fail);
            const top = flagged.length ? 30 : 12, axisY = top + 22, H = axisY + 26;
            const chart = svg("svg", { class: "sm-qr-strip", viewBox: "0 0 " + W + " " + H, role: "img",
                "aria-label": m.title + ": each image's median" });
            if (m.low !== null && m.low !== undefined) {
                chart.append(svg("rect", { class: "sm-qr-strip-band", x: X(m.low) - 4, y: top + 8, width: Math.max(8, X(m.high) - X(m.low) + 8), height: 28, rx: 6 }));
            }
            if (m.center !== null && m.center !== undefined) {
                chart.append(svg("line", { class: "sm-qr-strip-center", x1: X(m.center), x2: X(m.center), y1: top + 4, y2: axisY + 4 }));
            }
            chart.append(svg("line", { class: "sm-qr-hist-axis", x1: L, x2: W - R, y1: axisY + 4, y2: axisY + 4 }));
            ticks(lo, hi, 6).forEach((t) => {
                if (t < lo || t > hi) return;
                chart.append(svg("line", { class: "sm-qr-hist-tick", x1: X(t), x2: X(t), y1: axisY + 4, y2: axisY + 8 }),
                    svg("text", { class: "sm-qr-hist-label", x: X(t), y: axisY + 20, "text-anchor": "middle" }, num(t)));
            });
            mine.slice().sort((a, b) => a.fail - b.fail).forEach((r) => {
                const dot = svg("circle", { class: r.fail ? "sm-qr-strip-fail" : "sm-qr-strip-dot", cx: X(r.median), cy: top + 22, r: r.fail ? 7 : 5 });
                dot.append(svg("title", null, r.image + ": " + num(r.median) + (r.fail ? " · unlike the rest" : "")));
                chart.append(dot);
            });
            flagged.forEach((r) => {
                const x = X(r.median);
                const anchor = x < W * 0.2 ? "start" : x > W * 0.8 ? "end" : "middle";
                chart.append(svg("text", { class: "sm-qr-strip-name", x, y: top + 4, "text-anchor": anchor },
                    r.image + " · " + num(r.median) + (m.center ? " · " + times(ratio(r.median, m.center)) : "")));
            });
            const said = m.center !== null && m.center !== undefined
                ? (flagged.length ? "The other " : "All ") + (m.n_others || "") + " images: median " + num(m.center) + (m.low !== m.high ? ", range " + num(m.low) + "–" + num(m.high) : "")
                : "";
            return h("figure.sm-qr-hist-fig.sm-qr-strip-fig", null,
                h("figcaption.sm-qr-strip-head", null, h("strong", null, m.title), h("span.sm-muted", null, said)), chart);
        }).filter(Boolean);
        return h("div.sm-qr-strips", null, why, ...panels,
            h("p.sm-qr-cap", null, h("span.sm-qr-key.is-flag"), "Unlike the rest", h("span.sm-qr-key.is-dim"), "Other images",
                h("span.sm-qr-key.is-band"), "The other images' range",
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
                "Flags changed since your last review: decide again.") : null);

        // -- how much
        const tile = (label, value, sub) => h("div.sm-qr-tile", null, h("span.sm-qr-tile-label", null, label),
            h("strong.sm-qr-tile-value", null, value), sub ? h("span.sm-qr-tile-sub", null, sub) : null);
        const tiles = h("div.sm-qr-tiles");
        const paintTiles = () => {
            const s = stats();
            const withFlags = Object.keys(s.images).filter((k) => s.images[k]).length;
            tiles.textContent = "";
            tiles.append(...[
                tile(isCycles ? (M().outOf(ledger, S.decisions).length ? "Lost or left out" : "Lost by cycle " + M().throughOf(ledger, S.decisions)) : "Flagged",
                    n(s.flagged) + " " + (s.flagged === 1 ? "cell" : "cells"), api.share(s.flagged, S.imp.n) + " of all cells"),
                single ? null : tile(f.unit === "images" ? "Images left out" : isCycles ? "Images losing cells" : "Images with flags", withFlags + " of " + imageNames.length, null),
                tile("No other flag", n(s.only), s.flagged ? api.share(s.only, s.flagged) + " of the flagged cells" : null),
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
                if (d.kind === "images") { dist.append(imageStrip(d)); return; }
                const bar = h("div.sm-qr-move-bar", { "aria-live": "polite" });
                watchBar(bar);
                const where = d.image && !single ? " in " + d.image : "";
                const fig = histogram(d, f, d.move ? {
                    onPreview: (value, count, moved) => { preview(moved ? { value, count, now: d.n_flagged, move: d.move, fig, where } : null); paintBar(value, count, moved); },
                    onPick: (value) => { picked = value; },
                } : null);
                let picked = d.move ? d.move.value : null;
                function paintBar(value, count, moved) {
                    const mv = d.move;
                    bar.textContent = "";
                    bar.classList.toggle("is-moved", moved);
                    if (!moved) {
                        bar.append(icon("info", "xs"), h("span.sm-qr-move-text", null, "Drag the cut-off, or use the arrow keys, to preview another."));
                        if (mv.value !== mv.default) {
                            bar.append(h("span.sm-qr-move-was", null, "Moved from " + settingWords(mv, mv.default) + "."),
                                h("button.sm-qr-link", { type: "button", onclick: () => api.moveCutoff(f.id, null) },
                                    "Back to " + settingWords(mv, mv.default)));
                        }
                        return;
                    }
                    bar.append(h("span.sm-qr-move-said", null,
                        "New cut-off ", h("strong", null, settingWords(mv, value)), " (now " + settingWords(mv, mv.value) + ") · about ",
                        h("strong", null, n(count) + " cells"), " flagged" + where + " (now " + n(d.n_flagged) + ")"),
                    pendingActions(),
                    h("p.sm-qr-move-note", null, "Preview only. Apply reruns Check quality for every image; your decisions carry over."));
                }
                dist.append(fig);
                if (d.move && fig.reset) dist.append(bar);
                const band = [d.low_range, d.high_range].some((r) => r && r[0] !== r[1]);
                if (band) dist.append(h("p.sm-qr-note", null, "The band: the range of the images' own cut-offs."));
            }).catch((err) => {
                if (ask !== distAsk) return;
                dist.textContent = "";
                dist.append(h("p.sm-qr-empty", { role: "alert" }, (err && err.message) || "The values could not be read."));
            });
        }

        let cycleNode = null, cyc = null, cycTimer = 0;
        const cycInfo = isCycles && ledger.cycles ? ledger.cycles.panel || null : null;
        // The images "Remove samples" leaves out at a cycle (scimapCells.cycleUnder), sorted for comparing.
        const underAt = (through) => (cycInfo && window.ScimapCells && window.ScimapCells.cycleUnder
            ? window.ScimapCells.cycleUnder(cycInfo, through).map(String).sort() : []);
        const sameList = (a, b) => JSON.stringify(a.slice().sort()) === JSON.stringify(b.slice().sort());
        // A sample column with 2 to 8 groups among the cycle panel's images: what each choice leaves per group.
        function cycleGroups() {
            const names = ((cycInfo && cycInfo.images) || []).map((i) => String(i.image));
            for (const s of S.data.samples || []) {
                const values = {};
                names.forEach((name) => { const v = (s.values || {})[name]; if (v !== undefined && v !== null && v !== "") values[name] = String(v); });
                const groups = Array.from(new Set(Object.values(values))).sort((a, b) => a.localeCompare(b, undefined, { numeric: true }));
                if (groups.length >= 2 && groups.length <= 8) return { column: s.column, values, names: groups };
            }
            return null;
        }
        function cyclePanel() {
            const panel = cycInfo;
            if (!panel || !window.ScimapCells || !window.ScimapCells.cyclePanel) return null;
            cyc = { info: panel, through: M().throughOf(ledger, S.decisions), on: true, out: new Set(M().outOf(ledger, S.decisions)),
                kept: M().choice(S.decisions, f) === "keep", groups: cycleGroups(),
                imageColumn: S.data.image_column, listeners: [], width: 960, height: 200 };
            return window.ScimapCells.cyclePanel(cyc, api.ctx(), () => {
                clearTimeout(cycTimer);
                cycTimer = setTimeout(() => {
                    const made = S.decisions[f.id] || {};
                    const before = M().throughOf(ledger, S.decisions);
                    let out = Array.from(cyc.out).map(String).sort();
                    // Removing samples follows the cycle: at a new cycle, the images under the line at that one.
                    if (cyc.through !== before && out.length && sameList(out, underAt(before))) out = underAt(cyc.through);
                    const same = Number(made.through) === cyc.through && sameList((made.out || []).map(String), out);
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
                const kept = M().choice(S.decisions, f) === "keep";
                if (through !== cyc.through || kept !== cyc.kept || JSON.stringify(out) !== JSON.stringify(Array.from(cyc.out).sort())) {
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
            isCycles ? h("p.sm-qr-note", null, "Markers after the cycle kept through are dropped. The cells lost before it are removed,"
                + " or with Remove samples the images that lost the most go whole.") : null);
        updaters.push(paintTiles);

        // -- where
        // A map that zooms (the GPU, ScimapQcMap) where the browser draws WebGL2, over the image when one is linked;
        // else the drawn picture.
        const mapName = h("span.sm-qr-map-name");
        // Previous and next image, in the list's order (worst first, as searched): buttons, and [ and ] anywhere in
        // the review but a text field.
        let shownRows = [];
        function stepImage(by) {
            const rows = shownRows.length ? shownRows : ranked();
            if (!rows.length) return;
            const k = rows.findIndex((r) => r.image === image);
            const next = rows[(k < 0 ? 0 : (k + by + rows.length) % rows.length)];
            if (next && next.image !== image) pick(next.image);
        }
        function stepper() {
            const go = (by, glyph, tip) => h("button.sm-qr-step", { type: "button", "aria-label": tip, "data-tooltip": tip,
                onclick: () => stepImage(by) }, icon(glyph, "xs"));
            return h("span.sm-qr-steps", null, go(-1, "chevL", "Previous image ( [ )"), go(1, "chevR", "Next image ( ] )"));
        }
        const onStepKey = (e) => {
            if (single || e.metaKey || e.ctrlKey || e.altKey || (e.key !== "[" && e.key !== "]")) return;
            const t = e.target;
            if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
            if (!node.isConnected) return;
            e.preventDefault();
            stepImage(e.key === "]" ? 1 : -1);
        };
        document.addEventListener("keydown", onStepKey);
        const mapCount = h("span.sm-qr-map-count");
        const viewer = window.ScimapQcMap && window.ScimapQcMap.supported()
            ? window.ScimapQcMap.create({ label: f.title + ": the image's cells, flagged ones in orange", onOpen: () => api.viewInTissue(f.id, image),
                prefs: { get: (k, d) => api.fold("map:" + k, d), set: (k, v) => api.setFold("map:" + k, v) },
                lead: h("span.sm-qr-map-lead", null, single ? null : stepper(), mapName),
                caption: h("span.sm-qr-map-said", null, mapCount) })
            : null;
        const mapImg = viewer ? null : h("img.sm-qr-map-img", { alt: "", decoding: "async" });
        const mapWait = h("div.sm-qr-viewer-wait", { hidden: true }, h("span.sm-qr-spin", { "aria-hidden": "true" }), "Placing the cells…");
        let shownImage = null, mapAsk = 0;
        // -- a dragged cut-off, live: the map's flags recounted from each cell's value on the cut-off's own scale
        // (review/values.bin) as the line moves, nothing run; and a bar pinned to the foot of the page until it is
        // applied or put back.
        let baseLit = null, pending = null, liveFrame = 0;
        // The controls sit in the bar under the chart; once that bar is scrolled away, the same ones slide in at the
        // foot of the page, so a moved cut-off is never left without a way to apply it or put it back.
        const pendingCard = h("div.sm-qr-pending", { role: "region", "aria-label": "Cut-off not applied yet", "aria-hidden": "true" });
        const pendingDock = h("div.sm-qr-pending-dock", null, pendingCard);
        let barSeen = true, barWatch = null;
        function watchBar(bar) {
            if (barWatch) barWatch.disconnect();
            if (!window.IntersectionObserver) return;
            barWatch = new IntersectionObserver((seen) => { barSeen = seen[seen.length - 1].isIntersecting; paintPending(); });
            barWatch.observe(bar);
        }
        function preview(next) {
            pending = next;
            paintPending();
            cancelAnimationFrame(liveFrame);
            liveFrame = requestAnimationFrame(liveMap);
        }
        function liveMap() {
            if (!viewer || !baseLit || !image) return;
            if (!pending) { viewer.flags(baseLit); paintCount(null); return; }
            const want = image, mine = pending;
            api.values(f.id, want).then((vals) => {
                if (pending !== mine || image !== want || !baseLit || vals.length !== baseLit.length) return;
                const k = mine.value, side = mine.move.side, neighbors = mine.move.kind === "neighbors";
                const lowSide = side === "low" || side === "both", highSide = side === "high" || side === "both";
                const lit = new Uint8Array(vals.length);
                let count = 0;
                for (let i = 0; i < vals.length; i++) {
                    const v = vals[i];
                    const on = v !== v ? baseLit[i] : neighbors ? v < k : (lowSide && v < -k) || (highSide && v > k);
                    if (on) { lit[i] = 1; count++; }
                }
                viewer.flags(lit);
                paintCount(count);
            }).catch(() => { /* the map keeps the run's flags */ });
        }
        function paintCount(live) {
            const total = totals[image] || 0;
            mapCount.classList.toggle("is-preview", live !== null);
            if (live === null) { const k = stats().images[image] || 0; mapCount.textContent = n(k) + " of " + n(total) + " cells · " + api.share(k, total); return; }
            mapCount.textContent = n(live) + " of " + n(total) + " cells with the new cut-off (now " + n(stats().images[image] || 0) + ") · preview";
        }
        function pendingActions() {
            if (!pending) return null;
            const mv = pending.move;
            return h("div.sm-qr-pending-actions", null,
                h("button.sm-qr-pending-reset", { type: "button", onclick: () => { if (pending && pending.fig.reset) pending.fig.reset(); } }, "Put it back"),
                h("button.sm-qr-pending-apply", { type: "button", onclick: () => api.moveCutoff(f.id, pending.value) },
                    icon("check", "xs"), h("span", null, "Apply " + settingWords(mv, pending.value))));
        }
        function paintPending() {
            const on = !!pending && !barSeen;
            pendingCard.classList.toggle("is-on", on);
            pendingCard.setAttribute("aria-hidden", on ? "false" : "true");
            pendingDock.classList.toggle("is-on", on);
            if (!pending) return;
            const mv = pending.move;
            pendingCard.textContent = "";
            pendingCard.append(
                h("span.sm-qr-pending-dot", { "aria-hidden": "true" }),
                h("div.sm-qr-pending-text", null,
                    h("strong", null, f.title + ": " + settingWords(mv, pending.value)),
                    h("span", null, "Not applied · about " + n(pending.count) + " cells (now " + n(pending.now) + ")")),
                pendingActions());
            pendingCard.querySelectorAll("button").forEach((b) => { b.tabIndex = on ? 0 : -1; });
        }
        function drawMap() {
            if (!image) return;
            const k = stats().images[image] || 0;
            mapName.textContent = image;
            mapCount.textContent = n(k) + " of " + n(totals[image] || 0) + " cells · " + api.share(k, totals[image] || 0);
            if (!viewer) {
                mapImg.src = api.mapUrl(f.id, image, 560);
                mapImg.alt = "Cells of " + image + ", " + f.title.toLowerCase() + " lit in orange";
                return;
            }
            const want = image, ask = ++mapAsk;
            const through = isCycles ? M().throughOf(ledger, S.decisions) : null;
            const fresh = shownImage !== want;
            if (fresh) mapWait.hidden = false;
            Promise.all([api.points(want), api.flags(f.id, want, through)]).then(([xy, lit]) => {
                if (ask !== mapAsk) return;
                mapWait.hidden = true;
                baseLit = lit;
                if (fresh) {
                    viewer.show(xy, lit);
                    shownImage = want;
                    // The image under the cells, when it has a picture; the cells never wait for it. Without one the
                    // frame says why at once (server/tissue.py answers from the record), and the map says it.
                    api.frame(want).then((frame) => {
                        if (ask !== mapAsk && shownImage !== want) return;
                        if (!frame || frame.none) { viewer.image(null, frame && frame.none ? frame.none : ""); return; }
                        viewer.image({ frame, tileUrl: (level, x, y, channel) => api.tileUrl(frame, level, x, y, channel),
                            labelUrl: (level, x, y) => api.labelUrl(frame, level, x, y) });
                    }).catch(() => viewer.image(null, "The image could not be read; the cells are drawn on their own."));
                } else viewer.flags(lit);
                if (pending) liveMap();
            }).catch((err) => {
                if (ask !== mapAsk) return;
                mapWait.hidden = false;
                mapWait.textContent = (err && err.message) || "The cells could not be placed.";
            });
        }
        const map = viewer
            ? h("figure.sm-qr-map", null, h("div.sm-qr-viewer-host", null, viewer.node))
            : h("figure.sm-qr-map", null, h("button.sm-qr-map-btn", { type: "button", "data-tooltip": "View in tissue", "aria-label": "View in tissue",
                onclick: () => api.viewInTissue(f.id, image) }, mapImg),
            h("figcaption.sm-qr-cap", null, h("span.sm-qr-key.is-flag"), "Flagged", h("span.sm-qr-key.is-dim"), "Every other cell",
                h("span.sm-spacer"), mapName, mapCount));
        if (viewer) viewer.stage.append(mapWait);
        function pick(name) {
            image = name;
            api.setImage(f.id, name);
            drawMap();
            paintList();
            if (scope === "image") drawDist();
            gallery.reload();
        }
        function imageRow(r, thumb, top) {
            const on = r.image === image;
            return h("button.sm-qr-image" + (on ? ".is-on" : "") + (thumb ? ".has-thumb" : ""), { type: "button", role: "listitem",
                "aria-current": on ? "true" : null, onclick: () => pick(r.image), title: r.image },
            thumb ? h("img.sm-qr-image-thumb", { src: api.mapUrl(f.id, r.image, 120), alt: "", loading: "lazy", decoding: "async" }) : null,
            h("span.sm-qr-image-name", null, r.image),
            h("span.sm-qr-image-bar", { "aria-hidden": "true" }, h("span", { style: { width: Math.min(100, 100 * r.share / Math.max(1e-9, top || 1)).toFixed(1) + "%" } })),
            h("span.sm-qr-image-n", null, n(r.flagged) + " · " + api.share(r.flagged, r.n)));
        }
        function spread(rows) {
            const bands = [["none", (s) => s === 0], ["under 0.5%", (s) => s > 0 && s < 0.005], ["0.5–2%", (s) => s >= 0.005 && s < 0.02],
                ["2–10%", (s) => s >= 0.02 && s < 0.1], ["above 10%", (s) => s >= 0.1]];
            const counts = bands.map(([label, test]) => [label, rows.filter((r) => test(r.share)).length]).filter(([, k]) => k);
            const most = counts.slice().sort((a, b) => b[1] - a[1])[0];
            const rest = counts.filter((c) => c !== most).map(([label, k]) => k + (label === "none" ? " with none" : " at " + label));
            // Each part kept on one line, so a narrow column wraps between them and never inside "2–10%".
            const parts = ["Most " + (most[0] === "none" ? "have none" : "at " + most[0])].concat(rest);
            return parts.flatMap((t, k) => (k ? [" · ", h("span.sm-qr-nowrap", null, t)] : [h("span.sm-qr-nowrap", null, t)]));
        }
        // The images beside the map, worst first: as tall as the map and scrolling, with a search and (when the
        // notebook has sample columns) a grouping, so a dataset of hundreds of images reads as easily as three.
        const list = h("div.sm-qr-images", { role: "list", "aria-label": "Images, worst first" });
        const filter = h("input", { type: "search", placeholder: "Search " + imageNames.length + " images",
            "aria-label": "Search images", value: api.fold("imageFilter", ""), autocomplete: "off", spellcheck: "false" });
        filter.qrCancel = () => { if (!filter.value) return false; filter.value = ""; api.setFold("imageFilter", ""); paintList(); return true; };
        const samples = S.data.samples || [];
        const by = samples.length ? h("select.sm-qr-select", { "aria-label": "Group by" },
            h("option", { value: "" }, "No grouping"), samples.map((s) => h("option", { value: s.column }, "By " + s.column))) : null;
        if (by) by.value = api.fold("groupBy", "");
        const listSaid = h("p.sm-qr-images-said");
        function paintList() {
            const q = filter.value.trim().toLowerCase();
            const all = ranked();
            const top = all.length ? all[0].share : 1;
            const mine = all.filter((r) => !q || r.image.toLowerCase().includes(q));
            shownRows = mine;
            const thumbs = !many;
            list.textContent = "";
            listSaid.textContent = "";
            if (q) listSaid.textContent = mine.length + " of " + all.length + " images";
            else if (many) listSaid.append(...spread(all));
            if (!mine.length) { list.append(h("p.sm-qr-empty", null, "No image matches.")); return; }
            const column = by && by.value ? samples.find((s) => s.column === by.value) : null;
            if (!column) { mine.forEach((r) => list.append(imageRow(r, thumbs, top))); return; }
            const groups = new Map();
            mine.forEach((r) => {
                const g = column.values[r.image] || "(none)";
                if (!groups.has(g)) groups.set(g, []);
                groups.get(g).push(r);
            });
            Array.from(groups.entries()).sort((a, b) => String(a[0]).localeCompare(String(b[0]), undefined, { numeric: true })).forEach(([g, rs]) => {
                const k = rs.reduce((x, r) => x + r.flagged, 0), t = rs.reduce((x, r) => x + r.n, 0);
                list.append(h("div.sm-qr-group-head", null, h("strong", null, g), h("span", null, n(k) + " of " + n(t) + " · " + api.share(k, t))));
                rs.forEach((r) => list.append(imageRow(r, thumbs, top)));
            });
        }
        filter.addEventListener("input", () => { api.setFold("imageFilter", filter.value); paintList(); });
        if (by) by.addEventListener("change", () => { api.setFold("groupBy", by.value); paintList(); });
        const where = single
            ? section("where", "Where", map)
            : section("where", "Where",
                h("div.sm-qr-where", null, map, h("aside.sm-qr-where-side", { "aria-label": "Images" },
                    h("div.sm-qr-where-head", null, h("strong", null, "Images"), h("span", null, "worst first")),
                    h("div.sm-qr-where-tools", null, h("label.sm-search.sm-qr-search", null, icon("search"), filter), by),
                    listSaid,
                    list)));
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
            const node = isCycles && !image ? null : fold(api, "cells:" + f.id, [document.createTextNode("Look at the cells "),
                h("span.sm-qr-fold-aside", null, "(thumbnails of selected cells)")], false, () => { shown = true; load(); return box; });
            return { node, reload: () => load() };
        })();

        // -- decision: first on the page, a card tinted by where it stands, the choice before the evidence
        const nb = api.neighbors(f.id);
        const label = (id) => (id === "overview" ? "Overview" : id === "summary" ? "Summary" : api.title(id));
        const noun = f.unit === "images" ? "images" : "cells";
        // The cycles finding removes in one of two ways, each a card under the question (remove the lost cells, or the
        // images that lost the most), with Keep every cycle beside the question.
        const cycOptions = !!cycInfo && !!window.ScimapCells && !!window.ScimapCells.cycleKeeps;
        const options = cycOptions ? [["keep", "Keep every cycle", "check"]]
            : [["exclude", isCycles ? "Exclude the lost cells" : "Exclude these " + noun, "minus"],
                ["keep", isCycles ? "Keep every cycle" : "Keep them", "check"]];
        const buttons = options.map(([value, text, glyph]) => h("button.sm-qr-choice.is-" + value, { type: "button", role: "radio",
            onclick: () => api.decide(f.id, Object.assign({ choice: value },
                isCycles && value === "exclude" && (S.decisions[f.id] || {}).through === undefined ? { through: M().throughOf(ledger, S.decisions) } : {})) },
        icon(glyph, "xs"), h("span", null, text)));
        const group = h("div.sm-qr-choices", { role: cycOptions ? "group" : "radiogroup", "aria-label": "Decision on " + f.title }, buttons);
        const cycMode = () => (M().choice(S.decisions, f) === "exclude" ? (M().outOf(ledger, S.decisions).length ? "samples" : "cells") : null);
        const cycCards = cycOptions ? h("div.sm-qr-cyc-options", { role: "radiogroup", "aria-label": "What to remove" }) : null;
        const paintCycCards = () => {
            if (!cycCards) return;
            const C = window.ScimapCells;
            const through = M().throughOf(ledger, S.decisions);
            const mode = cycMode();
            const out = M().outOf(ledger, S.decisions).map(String);
            const under = underAt(through);
            const markers = (ledger.markers || []).length;
            const line = Math.round(100 * Number(cycInfo.image_out !== undefined ? cycInfo.image_out : 0.7));
            const p = Math.max(0, (cycInfo.cycles || []).findIndex((c) => c.index === through));
            const sorted = (cycInfo.images || []).slice().sort((a, b) => a.kept[p] - b.kept[p]);
            // What the choice keeps, said as kept (owner 2026-12-11: a bare "73.7% of cells" read as removed). The share
            // weighs each image by its cells; the bars below are one per image, so the counts carry the weighting.
            const short = (v) => (window.ScimapFormat && window.ScimapFormat.short ? window.ScimapFormat.short(v) : n(Math.round(v)));
            const keepsWords = (k) => "Kept: " + k.images + " of " + k.of_images + " images · " + short(k.cells) + " of "
                + short(k.of_cells) + " cells (" + api.share(k.cells, k.of_cells) + ")"
                + (markers ? " · " + k.markers + " of " + k.of_markers + " markers" : "");
            const option = (id, title, gone, said, disabled) => {
                const on = mode === id;
                const k = C.cycleKeeps(cycInfo, through, gone, markers);
                const left = new Set(gone);
                return h("button.sm-qr-cyc-opt" + (on ? ".is-on" : ""), { type: "button", role: "radio", "aria-checked": String(on), disabled,
                    onclick: () => api.decide(f.id, { choice: "exclude", through, out: id === "samples" ? gone : [] }) },
                h("span.sm-qr-cyc-opt-title", null, icon("minus", "xs"), h("span", null, title)),
                h("span.sm-qr-cyc-opt-counts", null, keepsWords(k)),
                h("span.sm-qr-cyc-opt-said", null, said),
                h("span.sm-qr-cyc-cols", { "aria-hidden": "true" }, sorted.map((img) => left.has(String(img.image))
                    ? h("span.sm-qr-cyc-col.is-out")
                    : h("span.sm-qr-cyc-col", null, h("span.sm-qr-cyc-col-kept", { style: { height: (100 * img.kept[p]).toFixed(1) + "%" } })))));
            };
            const byHand = mode === "samples" && !sameList(out, under);
            const gone = mode === "samples" ? out : under;
            cycCards.textContent = "";
            cycCards.append(...[
                option("cells", "Remove cells", [], "Every image stays. The cells that lost their nucleus by cycle " + through + " are removed.", false),
                imageNames.length < 2 ? null : option("samples", "Remove samples", gone,
                    byHand ? plural(gone.length, "image") + " left out by hand. The lost cells in the rest are removed too."
                        : gone.length ? plural(gone.length, "image") + " keeping under " + line + "% of their cells by cycle " + through
                            + " left out. The lost cells in the rest are removed too."
                            : "No image keeps under " + line + "% of its cells by cycle " + through + ": nothing to leave out.",
                    !gone.length)].filter(Boolean));
        };
        updaters.push(paintCycCards);
        const kicker = h("span.sm-qr-dc-kicker");
        const question = h("strong.sm-qr-dc-q");
        const suggestion = h("p.sm-qr-suggest");
        const onward = h("button.sm-qr-dc-next", { type: "button", onclick: () => api.go(nb.next) },
            h("span", null, "Next: " + label(nb.next)), icon("chevR", "xs"));
        const card = h("section.sm-qr-sec.sm-qr-dc", { "data-sec": "decide" });
        const paintDecision = () => {
            // Nothing to decide: the card stays "none", and the way on is there at once.
            if (none) { card.dataset.state = "none"; onward.hidden = false; return; }
            const c = M().choice(S.decisions, f);
            const by = (S.decisions[f.id] || {}).by === "suggestion" ? " · the suggestion" : "";
            card.dataset.state = c === "exclude" ? "out" : c === "keep" ? "kept" : "open";
            kicker.textContent = c === "exclude" ? (cycOptions ? "Decided: remove " + cycMode() : "Decided: excluded") + by
                : c === "keep" ? "Decided: kept" + by : "Your decision";
            const k = stats().flagged;
            question.textContent = cycOptions && imageNames.length >= 2
                ? "Keep markers through cycle " + M().throughOf(ledger, S.decisions) + ": remove the lost cells, or the images that lost the most?"
                : isCycles ? "Keep markers through cycle " + M().throughOf(ledger, S.decisions) + " and remove the cells lost before it?"
                : f.unit === "images" ? ((m) => (m === 1 ? "Leave this image" : "Leave these " + plural(m, "image")) + " out of the analysis?")(
                    Object.keys(stats().images).filter((i) => stats().images[i]).length)
                    : "Leave these " + n(k) + " " + (k === 1 ? "cell" : "cells") + " out of the analysis?";
            buttons.forEach((b, i) => { const on = options[i][0] === c; b.setAttribute("aria-checked", String(on)); b.classList.toggle("is-on", on); });
            suggestion.textContent = "";
            const sugOut = isCycles && ledger.cycles ? (ledger.cycles.suggest_out || []).map(String) : [];
            const what = isCycles && f.suggest === "exclude"
                ? (cycOptions ? (sugOut.length ? "remove samples" : "remove cells") : "exclude") + ", keeping cycles through " + ledger.cycles.suggest_through
                : f.suggest || "keep";
            // Taking the cycles suggestion takes its cycle and its images too, not only its choice.
            const take = isCycles && f.suggest === "exclude" ? { choice: "exclude", through: ledger.cycles.suggest_through, out: sugOut }
                : { choice: f.suggest || "keep" };
            suggestion.append(icon("info", "xs"), h("span", null, h("strong", null, "Suggested: " + what + ". "), f.suggest_why || "",
                c ? null : " ", c ? null : h("button.sm-qr-link", { type: "button", onclick: () => api.decide(f.id, take) },
                    "Use the suggestion")));
            onward.hidden = !c;
        };
        updaters.push(paintDecision);
        const refine = !isCycles && f.unit !== "images" && !single ? fold(api, "refine:" + f.id, "Refine: except in some images", false, () => {
            const box = h("div.sm-qr-refine");
            const draw = () => {
                box.textContent = "";
                const except = new Set(((S.decisions[f.id] || {}).except || []).map(String));
                box.append(h("p.sm-qr-note", null, "Ticked images keep these cells."));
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
            const already = s.already ? " (" + n(s.already) + " already out through other findings)" : "";
            impactLine.append(icon("minus", "xs"), h("span", null, c === "exclude" ? "Removes " : "Excluding removes ",
                h("strong", null, n(s.added) + (c === "exclude" ? " cells" : " more cells")), already + "."));
            const except = (S.decisions[f.id] || {}).except || [];
            if (except.length) impactLine.append(h("span", null, " Kept in " + plural(except.length, "image") + "."));
        };
        updaters.push(paintImpact);
        if (none) {
            card.dataset.state = "none";
            card.append(h("div.sm-qr-dc-main", null, h("div.sm-qr-dc-text", null, h("span.sm-qr-dc-kicker", null, "Nothing to decide"),
                h("strong.sm-qr-dc-q", null, "No cell has this flag in this run.")), onward));
        } else {
            // cycCards is null on every finding but the cycles one: Element.append would write it as "null".
            card.append(...[h("div.sm-qr-dc-main", null, h("div.sm-qr-dc-text", null, kicker, question), group), cycCards,
                h("div.sm-qr-dc-details", null, suggestion, impactLine, fragmentSize(api, f),
                    f.other ? h("p.sm-qr-other", null, icon("search", "xs"), h("span", null, h("strong", null, "What else it could be: "), f.other)) : null,
                    h("div.sm-qr-dc-foot", null, refine, h("span.sm-spacer"), onward))].filter(Boolean));
        }
        const decision = card;

        // -- what it is, folded
        const facts = [["What it is", f.what], ["The rule", f.rule], ["Usual cause", f.cause]].filter(([, v]) => v);
        const about = facts.length ? fold(api, "about", "Why these cells were flagged", false,
            () => h("dl.sm-qr-facts", null, facts.map(([k, v]) => [h("dt", null, k), h("dd", null, v)]))) : null;

        // -- previous / next
        // Two large targets, the finding before and the one after, each named: the way through the review.
        const way = (route, side) => h("button.sm-qr-way.is-" + side, { type: "button", onclick: () => api.go(route),
            "aria-label": (side === "prev" ? "Previous: " : "Next: ") + label(route) },
        side === "prev" ? h("span.sm-qr-way-arrow", { "aria-hidden": "true" }, icon("chevL")) : null,
        h("span.sm-qr-way-text", null, h("span.sm-qr-way-kicker", null, side === "prev" ? "Previous" : "Next"),
            h("span.sm-qr-way-title", null, label(route))),
        side === "next" ? h("span.sm-qr-way-arrow", { "aria-hidden": "true" }, icon("chevR")) : null);
        const nav = h("nav.sm-qr-nav", { "aria-label": "Findings" }, way(nb.prev, "prev"), way(nb.next, "next"));

        // A finding that flags no cell still shows its map and cells: after a cut-off moves, they are how one sees
        // what the new line would leave.
        const node = h("article.sm-qr-finding", { "data-finding": f.id }, head, decision, about, howMuch, where, gallery.node, nav, pendingDock);
        updaters.forEach((u) => u());
        drawDist();
        return { node, update: () => updaters.forEach((u) => u()), destroy: () => { document.removeEventListener("keydown", onStepKey); if (barWatch) barWatch.disconnect(); if (viewer) viewer.destroy(); } };
    }

    return { render, histogram, num };
})();
