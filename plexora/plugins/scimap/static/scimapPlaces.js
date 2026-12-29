// SCIMAP notebook: where two cell types meet, or one gathers along an edge, on the tissue map (scimapEmbed.js).
//
// The map draws the cells, the images and the legend as every tissue map does; this layer adds what the step found
// (`scatter.places`, read from cells/<id>/places.bin, server/places.py): the squares under the cells, colored by times
// expected, those at 5% FDR outlined; the pair and two switches on the plot's bar; the percentages under the legend;
// each image's share in the image list. With `only`, every cell without the other type near is gray, wherever it stands,
// and the squares stay as they are; along an edge, whatever lies outside a stretch found is gray.
//
// new ScimapPlaces.Layer(embed) -> { load(), clear(), colors(n, alpha), fill(g), outline(g), hover(p), paintChip(chip),
//   paintOpts(box), paintNote(node), metric(), legend(figure), csv() }
window.ScimapPlaces = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const FROM = 1, TO = 2, REGION = 4, FOUND = 8, NEXT = 16;
    const READ = 1, HERE = 2, SURE = 3;
    //: Two doublings each way, as SCIMAP Pro's map.
    const SPAN = 2;
    const SQUARE_ALPHA = 0.6;
    //: A cell of either type without the other near: its color this far toward white (pairs.PALE).
    const PALE = 0.62;
    const OTHER = [211, 217, 226], REGION_RGB = [152, 160, 174];

    const rgb = (hex) => {
        const v = parseInt(String(hex || "").replace("#", "").slice(0, 6), 16);
        return Number.isFinite(v) ? [(v >> 16) & 255, (v >> 8) & 255, v & 255] : [139, 147, 166];
    };
    /** 31%, 6.2%, 0%, <0.1%: a share as the step's own words say it (tissueshare.percent). */
    function percent(v) {
        if (v === null || v === undefined || Number.isNaN(v)) return "—";
        if (v === 0) return "0%";
        if (Math.abs(v) < 0.1) return "<0.1%";
        return (v < 0 ? "−" : "") + (Math.abs(v) >= 10 ? Math.round(Math.abs(v)) : Number(Math.abs(v).toPrecision(2))) + "%";
    }
    const times = (v) => (v >= 10 ? Math.round(v) : Number(v.toPrecision(2))) + "x expected";

    class Layer {
        constructor(embed) {
            this.e = embed;
            this.d = null;
            this.seq = 0;
            this.tip = h("div.sm-emb-placetip", { hidden: true, role: "status" });
            if (embed.plot) embed.plot.append(this.tip);
        }

        get spec() { return (this.e.scatter && this.e.scatter.places) || null; }

        words() {
            const edge = this.spec && this.spec.tool === "boundary";
            return { does: edge ? "Gather" : "Meet", found: edge ? "gather" : "meet", of: edge ? "edge" : "tissue", edge };
        }

        clear() {
            this.d = null;
            this.hot = -1;
            this.tip.hidden = true;
        }

        async load() {
            const e = this.e, spec = this.spec, seq = (this.seq += 1);
            this.hot = -1;
            this.tip.hidden = true;
            if (!spec || !spec.key || !e.o.cell || !e.state.info) { this.clear(); e.paintPlaces(); return; }
            try {
                const got = await e.data.places(e.o.cell, e.state.image || "", spec.key, e.state.info.stamp);
                if (seq !== this.seq) return;
                this.d = { m: got.meta, key: spec.key, image: e.state.image, ...got.arrays };
                this.stops = got.meta.stops.map(rgb);
            } catch (err) {
                if (seq !== this.seq) return;
                this.clear();
                e.flash(err.message || "The places could not be read.");
            }
            e.paintPlaces();
        }

        /** The color of `v` times expected. */
        paint(v) {
            const at = Math.max(0, Math.min(1, (Math.log2(v) + SPAN) / (2 * SPAN))) * (this.stops.length - 1);
            const k = Math.min(this.stops.length - 2, Math.floor(at)), f = at - k;
            return this.stops[k].map((c, i) => Math.round(c + (this.stops[k + 1][i] - c) * f));
        }

        /** Every square that was tested. Only cells near each other is about the cells: hiding the squares too left a pair
         *  below chance everywhere with none at all (owner, 2026-12-28). */
        shown(i) {
            return this.d.state[i] >= (this.spec.only && this.words().edge ? HERE : READ) && this.d.times[i] === this.d.times[i];
        }

        /** Each cell's color: the types asked about in their own (pale without a neighbor of the other, as the pair
         *  map draws them), the rest gray; a type hidden in the legend is not
         *  drawn. `null` before the squares are read. */
        colors(n, alpha) {
            const d = this.d, e = this.e, meta = e.colorMeta, codes = e.colorValues;
            // Another view of the same step was opened while its squares were still held.
            if (!d || !this.spec || d.flag.length !== n || !meta || meta.kind !== "category" || !codes) return null;
            const own = meta.colors.map(rgb), pale = own.map((c) => c.map((v) => Math.round(v + (255 - v) * PALE))), hidden = e.hiddenSet(), only = Boolean(this.spec.only);
            const out = new Uint8Array(4 * n);
            const faint = Math.round(alpha * (only ? 0.3 : 0.5));
            const near = d.m.cells.a.next !== undefined;
            for (let i = 0, o = 0; i < n; i += 1, o += 4) {
                const f = d.flag[i], code = codes[i];
                if (hidden.has(code)) continue;
                const mine = (f & (FROM | TO)) && (!only || (f & (near ? NEXT : FOUND)));
                const c = mine ? (near && !(f & NEXT) ? pale : own)[code] || REGION_RGB : f & REGION ? REGION_RGB : OTHER;
                out[o] = c[0]; out[o + 1] = c[1]; out[o + 2] = c[2];
                out[o + 3] = mine ? alpha : f & REGION ? Math.round(alpha * 0.55) : faint;
            }
            return out;
        }

        /** Square `i` on screen: [x, y, w, h]. */
        box(i) {
            const gl = this.e.gl, side = this.d.m.side;
            const [ax, ay] = gl.toScreen(this.d.x[i], this.d.y[i]);
            const [bx, by] = gl.toScreen(this.d.x[i] + side, this.d.y[i] + side);
            return [Math.min(ax, bx), Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay)];
        }

        /** The squares, under the cells. */
        fill(g) {
            if (!this.d || !this.spec || this.spec.squares === false) return;
            for (let i = 0; i < this.d.state.length; i += 1) {
                if (!this.shown(i)) continue;
                const [x, y, w, hgt] = this.box(i);
                g.fillStyle = "rgba(" + this.paint(this.d.times[i]).join(",") + "," + SQUARE_ALPHA + ")";
                const gap = w > 6 ? 0.5 : 0;
                g.fillRect(x + gap, y + gap, w - 2 * gap, hgt - 2 * gap);
            }
        }

        /** Over the cells: a box around each square that passes 5% FDR, and the one under the pointer. */
        outline(g, quiet) {
            if (!this.d || !this.spec || this.spec.squares === false) return;
            g.save();
            g.strokeStyle = "#1d2334";
            g.lineWidth = 1;
            for (let i = 0; i < this.d.state.length; i += 1) {
                if (this.d.state[i] === SURE) { const b = this.box(i); g.strokeRect(b[0] + 0.5, b[1] + 0.5, b[2] - 1, b[3] - 1); }
            }
            if (!quiet && this.hot >= 0) {
                g.lineWidth = 2;
                g.strokeStyle = "#0284c7";
                g.strokeRect(...this.box(this.hot));
            }
            g.restore();
        }

        said(i) {
            const w = this.words(), s = this.d.state[i], v = this.d.times[i], q = this.d.fdr[i];
            if (s < READ || !(v === v)) return ["Too few cells to test", ""];
            const does = s >= HERE ? w.does + " here" : "Not above chance";
            return [does, times(v) + (q === q ? " · FDR " + (q < 0.001 ? "<0.001" : Number(q.toPrecision(2))) : "")];
        }

        hover(p) {
            const d = this.d;
            let at = -1;
            if (d && p && this.e.gl && this.spec && this.spec.squares !== false) {
                const [x, y] = this.e.gl.toData(p[0], p[1]);
                for (let i = 0; i < d.state.length && at < 0; i += 1) {
                    if (x >= d.x[i] && x < d.x[i] + d.m.side && y >= d.y[i] && y < d.y[i] + d.m.side) at = i;
                }
                if (at >= 0 && this.spec && this.spec.only && !this.shown(at)) at = -1;
            }
            if (at !== this.hot) {
                this.hot = at;
                this.e.paintOverlay();
                if (at >= 0) {
                    const [head, more] = this.said(at);
                    this.tip.replaceChildren(h("b", null, head), more ? h("span", null, more) : "");
                }
            }
            this.tip.hidden = at < 0;
            if (at < 0) return;
            const wide = this.e.plot.clientWidth, w = this.tip.offsetWidth, tall = this.tip.offsetHeight;
            this.tip.style.left = Math.max(6, p[0] + 14 + w > wide ? p[0] - w - 12 : p[0] + 14) + "px";
            this.tip.style.top = Math.max(6, p[1] - tall - 10) + "px";
        }

        colorOf(name) {
            const meta = this.e.colorMeta;
            const k = meta && meta.kind === "category" ? meta.categories.map(String).indexOf(String(name)) : -1;
            return k >= 0 ? meta.colors[k] : "#8b93a6";
        }

        /** The pair on the plot's bar: A and B, each opening its own list; along an edge, the one type and its side. */
        paintChip(chip) {
            const s = this.spec, pick = this.e.o.onPlacesPick;
            chip.textContent = "";
            if (!s || !s.key) return;
            const dot = (name) => h("span.sm-emb-pairchip-dot", { style: { background: this.colorOf(name) } });
            const side = (key, name, said) => h("button.sm-emb-pairchip-side", { type: "button", "aria-haspopup": "dialog",
                "data-pair-side": key, "aria-label": said + ". Change", "data-tip": "Change the cell type",
                onclick: (ev) => pick && pick(ev.currentTarget, key) }, dot(name), h("span.sm-emb-pairchip-name", null, said),
            icon("chevD", "xs"));
            if (this.words().edge) { chip.append(side("one", s.a, s.said)); return; }
            chip.append(side("a", s.a, s.a), h("span.sm-emb-pairchip-arrow", { "aria-hidden": "true" }, "and"), side("b", s.b, s.b));
        }

        paintOpts(box) {
            const s = this.spec, set = this.e.o.onPairOpt, w = this.words();
            box.textContent = "";
            box.hidden = !(s && s.key && set);
            if (box.hidden) return;
            const one = (key, label, value, tip) => {
                const sw = window.ScimapUi.toggle({ on: value, label, onChange: (v) => set(key, v) });
                return h("label.sm-emb-pairopt", { "data-tip": tip }, sw.node, h("span", null, label));
            };
            box.append(one("area_squares", w.edge ? "Stretches" : "Squares", s.squares !== false, "Colored by times expected; outlined at 5% FDR"),
                one("area_only", w.edge ? "Only where they gather" : "Only cells near each other", Boolean(s.only),
                    w.edge ? "The rest of the tissue in gray" : "Every other cell in gray"));
        }

        /** The key on the map: the squares' color, and what an outline is. */
        paintKey() {
            const e = this.e, d = this.d;
            if (!e.heatKey) return;
            const on = Boolean(d && this.spec && this.spec.squares !== false);
            if (!on) { if (this.keyed) { e.heatKey.hidden = true; this.keyed = false; } return; }
            e.paintHeatKey("Times expected", "≤0.25x", "≥4x", "linear-gradient(90deg," + d.m.stops.join(",") + ")", false);
            if (d.m.has_fdr) e.heatKey.append(h("span.sm-emb-placekey", null, h("i", { "aria-hidden": "true" }),
                "5% FDR" + (d.state.some((s) => s === SURE) ? "" : ": none")));
            e.heatKey.hidden = false;
            this.keyed = true;
        }

        /** Rows of `[words, this image, every image, note]` in percent. */
        rows() {
            const m = this.d.m, w = this.words();
            const here = m.by_image[m.image] || {}, all = m.typical || {};
            return [[w.does, "share", "Where they " + w.found + ", chance included"],
                    ["By chance", "expected", "What shuffled labels give"],
                    ["Above chance", "beyond", "The two above, one less the other"],
                    ["At 5% FDR", "certain", "Squares that pass on their own"],
                    ["Tested", "tested", "Where enough cells could be read"]]
                .map(([said, key, tip]) => ({ said, key, tip, here: here[key], all: all[key] }));
        }

        /** The types asked about in the image on screen: name, cells, how many stand in a square found and how many
         *  have a neighbor of the other type. */
        types() {
            const m = this.d.m, one = this.words().edge || m.b === m.a;
            return [{ name: m.a, other: m.b, ...m.cells.a }, one ? null : { name: m.b, other: m.a, ...m.cells.b }].filter((t) => t && t.n);
        }

        /** What counts as a neighbor in this step. */
        nearText() {
            const m = this.d.m, len = this.e.lengths();
            return m.radius ? "within " + Math.round(m.radius * len.scale * 10) / 10 + " " + len.unit + " of" : "next to";
        }

        /** Percent of each type's cells near the other, beside what chance gives; null along an edge, or from a step whose
         *  neighbors cannot be told again. */
        nearRows() {
            const m = this.d.m, same = m.b === m.a, n = (v) => Math.round(v).toLocaleString("en-US");
            if (m.cells.a.next === undefined) return null;
            return this.types().map((t) => {
                const known = typeof t.chance === "number";
                return { name: t.name, other: t.other, here: (100 * t.next) / t.n, chance: known ? (100 * t.chance) / t.n : null,
                    tip: n(t.next) + " of " + n(t.n) + " are " + this.nearText() + " " + (same ? "another " : "") + t.other
                        + (known ? "; " + n(t.chance) + " with the cell types shuffled nearby" : "") };
            });
        }

        /** Percent of each type's cells inside the places found. */
        insideRows() {
            const w = this.words(), n = (v) => v.toLocaleString("en-US");
            return this.types().map((t) => ({ name: t.name, here: (100 * t.found) / t.n,
                tip: n(t.found) + " of " + n(t.n) + " stand in " + (w.edge ? "stretches" : "squares") + " where they " + w.found + " more than by chance" }));
        }

        /** The numbers under the legend: how many cells of each type are near the other first, and the share of the tissue
         *  folded under them. Along an edge, its share is the answer and stands open. */
        paintNote(node) {
            node.textContent = "";
            node.hidden = !this.d;
            if (!this.d) return;
            const m = this.d.m, w = this.words(), many = Boolean(m.typical), near = this.nearRows();
            node.classList.add("sm-emb-places");
            const head = (...said) => h("thead", null, h("tr", null, said.filter(Boolean).map((v) => (typeof v === "string" ? h("th", { scope: "col" }, v) : v))));
            const typed = (r) => h("th", { scope: "row" }, h("span.sm-emb-places-type", null,
                h("span.sm-emb-pairchip-dot", { style: { background: this.colorOf(r.name) } }), h("span", null, r.name)));
            const cell = (v) => h("td", null, percent(v));
            const tissue = h("table", null,
                head("% of the " + w.of, "This image", many ? h("th", { scope: "col", "data-tip": "The median of the " + m.n_images + " images that could be tested" }, "Median") : null),
                h("tbody", null, this.rows().map((r) => h("tr" + (r.key === "beyond" ? ".is-lead" : ""), null,
                    h("th", { scope: "row", "data-tip": r.tip }, r.said), cell(r.here), many ? cell(r.all) : null))));
            const inside = this.types().length ? h("table", null, head("% of cells in these places", "This image"),
                h("tbody", null, this.insideRows().map((r) => h("tr", { "data-tip": r.tip }, typed(r), cell(r.here))))) : null;
            if (!near) { node.append(tissue, inside || ""); return; }
            if (near.length) {
                const chance = near.some((r) => r.chance !== null);
                node.append(h("table", null, head(m.b === m.a ? "% near another" : "% near the other", "This image", chance ? "By chance" : null),
                    h("tbody", null, near.map((r) => h("tr", { "data-tip": r.tip }, typed(r), h("td.is-lead", null, percent(r.here)), chance ? cell(r.chance) : null)))),
                h("p.sm-emb-places-foot", null, "Near: " + (m.radius ? this.nearText().replace(/ of$/, "") : "neighbors") + (this.spec.only ? "." : ". Pale cells are not.")));
            }
            const side = this.e.lengths();
            node.append(h("details.sm-emb-places-more", { open: Boolean(this.open), ontoggle: (ev) => { this.open = ev.currentTarget.open; } },
                h("summary", null, icon("chevR", "xs"), h("span", null, "Where in the tissue they meet")),
                h("p.sm-emb-places-foot", null, "Squares of " + Math.round(m.side * side.scale).toLocaleString("en-US") + " " + side.unit
                    + " where the two are neighbors more than by chance."), tissue, inside || ""));
        }

        /** Each image's share above chance, for the list of images. */
        metric() {
            if (!this.d) return null;
            const out = {};
            Object.entries(this.d.m.by_image).forEach(([image, r]) => { if (r.beyond !== null) out[image] = r.beyond; });
            return { metric: out, label: "Above chance", format: percent };
        }

        /** The map's legend in a downloaded figure (scimapEmbed.js figureLegend's own pens). */
        legend(pen) {
            const s = this.spec, m = this.d.m, w = this.words();
            pen.title(s.said, "Where they " + w.found + (m.image ? ", " + m.image : ""));
            [...new Set([m.a, w.edge ? null : m.b].filter(Boolean))].forEach((name) => pen.swatch(name, rgb(this.colorOf(name)), 1));
            if (w.edge && m.focus) pen.swatch(m.focus, REGION_RGB, 0.7);
            pen.swatch("Other cells", OTHER, 1);
            if (s.squares !== false) {
                pen.gap();
                pen.ramp("Times expected", m.stops, "≤0.25x", "≥4x", [{ at: 0.25, text: "0.5x" }, { at: 0.5, text: "1x" }, { at: 0.75, text: "2x" }]);
                if (m.has_fdr) pen.text("Outlined: 5% FDR", 10);
                pen.gap();
                pen.gap();
            }
            const near = this.nearRows();
            (near || []).forEach((r) => pen.line(r.name + " " + this.nearText() + " " + (m.a === m.b ? "another" : r.other) + ": " + percent(r.here)
                + (r.chance === null ? "" : ", " + percent(r.chance) + " by chance")));
            // The share of the tissue is in the picture when it is open on the page.
            if (near && !this.open) return;
            this.rows().forEach((r) => pen.line(r.said + ": " + percent(r.here) + " of the " + w.of));
            this.insideRows().forEach((r) => pen.line(r.name + " where they " + w.found + ": " + percent(r.here)));
        }

        /** The squares of the image on screen as rows, `[header, rows]`. */
        csv() {
            const d = this.d;
            if (!d) return null;
            const said = this.e.lengths(), w = this.words();
            const states = ["too few cells", "not above chance", w.found, w.found + ", 5% FDR"];
            const num = (v, k) => (v === v ? Number(v.toPrecision(k)) : "");
            const rows = [];
            for (let i = 0; i < d.state.length; i += 1) {
                rows.push([d.m.image, num(d.x[i] * said.scale, 7), num(d.y[i] * said.scale, 7), num(d.m.side * said.scale, 5),
                    num(d.times[i], 3), num(d.fdr[i], 3), states[d.state[i]]]);
            }
            return [["image", "x (" + said.unit + ")", "y (" + said.unit + ")", "side (" + said.unit + ")", "times expected", "FDR", "result"], rows];
        }
    }

    return { Layer, percent };
})();
