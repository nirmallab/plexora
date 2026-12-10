// Subset: keep the cells that meet a set of conditions, as data of their own.
//
// Two columns. On the left, what is being subset ("Subsetting: All cells ·
// 352K cells · 4 images") and the conditions: a category keeps the values
// picked in the notebook's one list picker, a number keeps a range drawn over
// its distribution. Every condition must hold (there is no OR). On the right,
// what they keep, live: the count and share, how many each condition took
// away, the cells kept per image and per group of a "By" column, and where
// the kept cells are on one image (kept in ink, left out in red). All of it
// is SCIMAP Pro's own preview of the run (`tl.subset(preview=...)`, which
// reads obs only), asked again a moment after the conditions change.
//
// The run makes a data object the notebook's steps can be switched onto (the
// data switch in the top bar); the page says which data new steps start on.
window.ScimapSubset = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const UI = () => window.ScimapUi;
    const Kit = () => window.ScimapKit;
    const C = () => window.ScimapChecks;
    const fmt = {
        count: (v) => (window.ScimapFormat ? window.ScimapFormat.count(v) : n(v)),
        node: (v, noun) => (window.ScimapFormat ? window.ScimapFormat.countNode(v, noun) : h("span", null, n(v) + (noun ? " " + noun + (v === 1 ? "" : "s") : ""))),
    };
    const DELAY = 350;

    async function post(path, body) {
        const API = window.ScimapApi;
        const response = await fetch(API.url(path), { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body || {}) });
        let answer = null;
        try { answer = await response.json(); } catch (err) { answer = null; }
        if (!response.ok || !answer || answer.success === false) throw new API.Refusal(response.status, answer);
        return answer;
    }

    function nbPath(ctx, rest) {
        return "/api/notebooks/" + encodeURIComponent(ctx.nb.id) + rest;
    }

    /** `{count, of}` the conditions keep, from the server. */
    function count(ctx, cellId, where) {
        return post(nbPath(ctx, "/subset/count"), { cell: cellId, where });
    }

    function preview(ctx, cellId, body) {
        return post(nbPath(ctx, "/subset/preview"), Object.assign({ cell: cellId }, body)).then((a) => a.preview || {});
    }

    function columns(ctx) {
        const skip = new Set([ctx.work.x_column, ctx.work.y_column].filter(Boolean));
        return (ctx.work.columns || []).filter((c) => !skip.has(c.name) && (c.kind === "category" || c.kind === "number"));
    }

    function rowsOf(where) {
        return Object.entries(where || {}).map(([column, rule]) => ({ column, rule }));
    }

    function whereOf(rows) {
        const out = {};
        rows.forEach((r) => {
            if (!r.column) return;
            const rule = r.rule;
            if (Array.isArray(rule) && !rule.length) return;
            if (rule && !Array.isArray(rule) && !Object.keys(rule).some((k) => rule[k] !== undefined && rule[k] !== "" &&
                !(Array.isArray(rule[k]) && !rule[k].length))) return;
            out[r.column] = rule;
        });
        return out;
    }

    function plural(v, one, many) {
        return fmt.count(v) + " " + (Number(v) === 1 ? one : (many || one + "s"));
    }

    /** What the step subsets: its data object, its size and its images. */
    function sourceOf(cell, ctx, local) {
        const id = cell.data_id || "main";
        const entry = (ctx.view.data || []).find((d) => d.id === id) || {};
        const said = (local.preview && local.preview.source) || {};
        const main = id === "main";
        return { id, name: said.name || entry.name || (main ? "All cells" : "Subset"),
            cells: said.n_cells !== undefined && said.n_cells !== null ? said.n_cells : (main ? ctx.work.n_cells : entry.n_cells),
            images: said.images !== undefined ? said.images : (main ? (ctx.work.images || []).length : null) };
    }

    function needs(ctx) {
        return (ctx.status && ctx.status.needs && ctx.status.needs.subset) || (window.ScimapApi.needs || {}).subset || "";
    }

    // -- the form --------------------------------------------------------------------

    /** A node of the subset tree (scimapSubsetSheet.js): its filter is edited on the Subsets sheet, so the
     *  step shows what it keeps and the way there, not a form of its own. */
    function nodeOf(cell, ctx) {
        const nodes = ((ctx.view.subsets || {}).nodes) || [];
        const id = (cell.params || {}).node;
        return (id && nodes.find((n) => n.id === id)) || nodes.find((n) => n.cell === cell.id) || null;
    }

    /** [card, footer]: a subset the Subsets tree holds; its footer's primary opens it there. */
    function treeCard(cell, ctx, node) {
        const path = [];
        const nodes = ((ctx.view.subsets || {}).nodes) || [];
        for (let n = node; n; n = nodes.find((x) => x.id === n.parent)) path.unshift(n.name);
        const Cells = window.ScimapCells;
        return [h("div.sm-sub-done.is-node", null,
            h("div.sm-sub-done-head", null,
                h("span.sm-sub-done-icon", { "aria-hidden": "true" }, icon("filter", "sm")),
                h("div.sm-sub-done-text", null, h("strong", null, node.name),
                    h("span", null, ["All cells", ...path.slice(0, -1)].join(" › ")))),
            h("div.sm-sub-chips.is-conds", null, h("span.sm-sub-chip", null, node.words || "Every cell"))),
        Cells.stepBar(cell, ctx, { primary: Cells.opensButton("Open in Subsets", (e) => ctx.ws.openSubsets(e.currentTarget, node.id),
            { icon: "filter" }) })];
    }

    /** [the conditions and their preview, footer]. The footer holds Reset filters (quiet) and the primary, Make the
     *  subset; both follow the conditions as they change (`paintLeft`). */
    function form(cell, ctx) {
        const params = cell.params || {};
        if (params.review && params.review.cell) return reviewForm(cell, ctx, params.review);
        const tree = ctx.view.subsets && ctx.view.subsets.tree ? nodeOf(cell, ctx) : null;
        if (tree) return treeCard(cell, ctx, tree);
        const Cells = window.ScimapCells;
        const local = ctx.local(cell.id);
        if (!local.rows) local.rows = rowsOf(params.where);
        if (!local.rows.length) local.rows.push({ column: null, rule: [] });
        const cols = columns(ctx);
        const kinds = Object.fromEntries(cols.map((c) => [c.name, c.kind]));
        const left = h("div.sm-sub-left");
        const right = h("div.sm-sub-right", { "aria-live": "polite" });
        const wrap = h("div.sm-sub", { "data-guide": "subset.form" }, left, right);
        const waiting = needs(ctx);
        let timer = null;
        let seq = 0;
        const go = Cells.runButton(cell.run ? "Make it again" : Cells.actionLabel(ctx.tools[cell.tool]), () => ctx.run(cell.id));
        const resetBtn = h("button.sm-btn.sm-btn-quiet", { type: "button", onclick: () => {
            local.rows = [{ column: null, rule: [] }];
            save();
            paintLeft();
        } }, icon("undo", "xs"), h("span", null, "Reset filters"));
        const bar = Cells.stepBar(cell, ctx, { quiet: [resetBtn], primary: go });

        function save() {
            ctx.setParams(cell.id, { where: whereOf(local.rows) });
            schedule();
        }

        function schedule(now) {
            clearTimeout(timer);
            if (waiting) return;
            right.classList.add("is-busy");
            timer = setTimeout(load, now ? 0 : DELAY);
        }

        async function load() {
            const mine = ++seq;
            const firstImage = (ctx.work.images || [])[0];
            try {
                const answer = await preview(ctx, cell.id, { where: whereOf(local.rows), image: local.image || firstImage || null, by: local.by || null });
                if (mine !== seq || !wrap.isConnected) return;
                local.preview = answer;
                local.error = null;
            } catch (err) {
                if (mine !== seq || !wrap.isConnected) return;
                local.error = err;
            }
            right.classList.remove("is-busy");
            paintRight();
            paintLeft(true);
        }

        // -- left: the source, the conditions, the name and the actions --

        function paintLeft(keepFocus) {
            if (keepFocus && left.contains(document.activeElement) && document.activeElement.tagName === "INPUT") {
                // A number being typed: only the histograms change under it.
                left.querySelectorAll("[data-hist]").forEach((slot) => {
                    const row = local.rows.find((r) => r.column === slot.dataset.hist);
                    slot.replaceWith(histogram(row));
                });
                return;
            }
            const src = sourceOf(cell, ctx, local);
            left.innerHTML = "";
            left.append(h("div.sm-sub-source", null,
                h("span.sm-sub-source-k", null, "Subsetting"),
                h("strong", null, src.name),
                src.cells !== undefined && src.cells !== null ? h("span.sm-sub-dot", null, fmt.node(src.cells, "cell")) : null,
                src.images ? h("span.sm-sub-dot", null, plural(src.images, "image")) : null));
            const list = h("div.sm-sub-conds", { role: "group", "aria-label": "Conditions" });
            local.rows.forEach((row, i) => list.append(condition(row, i)));
            left.append(list,
                h("div.sm-sub-addrow", null,
                    h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => { local.rows.push({ column: null, rule: [] }); paintLeft(); } },
                        icon("plus", "xs"), h("span", null, "Add a condition")),
                    h("span.sm-sub-and-note", null, "A cell is kept when it meets every condition.")));
            const name = Kit().input({ value: params.name || "", placeholder: "Tumor cells", label: "Name of the subset" });
            name.input.addEventListener("change", () => {
                ctx.setParams(cell.id, { name: name.input.value.trim() || null });
            });
            left.append(h("label.sm-sub-name", null, h("span.sm-sub-label", null, "Name"), name.node));
            // The footer's actions follow the conditions: Make the subset waits for one that keeps a cell.
            const any = Object.keys(whereOf(local.rows)).length > 0;
            const kept = local.preview && !local.error ? local.preview.kept : null;
            go.disabled = !any || Boolean(waiting) || kept === 0;
            const why = waiting || (!any ? "Add a condition first" : kept === 0 ? "No cell meets every condition" : null);
            if (why) go.setAttribute("data-tooltip", why);
            else go.removeAttribute("data-tooltip");
            resetBtn.disabled = !any;
            left.append(h("p.sm-sub-keep", null, "The subset is new data; nothing is deleted. It stays in the notebook's folder until you keep it with Save data."));
        }

        function condition(row, i) {
            const items = cols.map((c) => ({ value: c.name, label: c.name, hint: c.kind === "number" ? "number" : (c.n ? c.n + " values" : "category") }));
            const pick = Kit().select({ value: row.column || "", items, empty: "Choose a column", title: "Column", noun: "columns",
                label: "Column of condition " + (i + 1), mono: true,
                onChange: (v) => {
                    row.column = v || null;
                    row.rule = kinds[row.column] === "number" ? {} : [];
                    save();
                    paintLeft();
                } });
            const remove = h("button.sm-icon-btn.sm-icon-btn-sm", { type: "button", "aria-label": "Remove this condition", "data-tooltip": "Remove",
                onclick: () => {
                    local.rows.splice(i, 1);
                    if (!local.rows.length) local.rows.push({ column: null, rule: [] });
                    save();
                    paintLeft();
                } }, icon("x", "xs"));
            const node = h("div.sm-sub-cond" + (row.column ? "" : ".is-empty"), null,
                h("div.sm-sub-cond-head", null, h("span.sm-sub-where", null, i ? "and" : "Where"), pick.node, remove));
            if (row.column && kinds[row.column] === "category") node.append(categoryBody(row));
            else if (row.column && kinds[row.column] === "number") node.append(numberBody(row));
            return node;
        }

        function categoryBody(row) {
            const exclude = Boolean(row.rule && !Array.isArray(row.rule) && row.rule.not);
            const chosen = (Array.isArray(row.rule) ? row.rule : (row.rule && row.rule.not) || []).map(String);
            const info = (ctx.work.columns || []).find((c) => c.name === row.column) || {};
            const values = info.categories || [];
            const mode = UI().segmented({ label: "Keep or leave out", value: exclude ? "drop" : "keep",
                choices: [{ value: "keep", label: "Keep" }, { value: "drop", label: "Leave out" }],
                onChange: (v) => { row.rule = v === "drop" ? { not: chosen } : chosen; save(); paintLeft(); } });
            const field = h("button.sm-ui-field.sm-sub-values", { type: "button", "aria-label": "Values of " + row.column, "aria-haspopup": "listbox",
                onclick: () => UI().pickList(field, { title: row.column, noun: "values", multiple: true, allowEmpty: true,
                    items: values.map((v) => ({ value: v, label: v })), value: chosen,
                    onChange: (picked) => { row.rule = exclude ? { not: picked } : picked; save(); paintLeft(); } }) },
            h("span.sm-ui-field-text", null, chosen.length ? (chosen.length === values.length ? "All " + values.length + " values" : chosen.length + " of " + values.length + " values") : "Choose values"),
            h("span.sm-ui-field-chev", null, icon("chevD", "xs")));
            const chips = chosen.length ? h("div.sm-sub-chips", null, chosen.slice(0, 8).map((v) => h("span.sm-sub-chip" + (exclude ? ".is-out" : ""), { title: v }, v)),
                chosen.length > 8 ? h("span.sm-sub-chip.is-more", null, "+" + (chosen.length - 8)) : null) : null;
            return h("div.sm-sub-cond-body", null, h("div.sm-sub-cond-line", null, mode.node, field), chips);
        }

        function numberBody(row) {
            const rule = row.rule && !Array.isArray(row.rule) ? row.rule : {};
            const hist = ((local.preview || {}).histograms || []).find((x) => x.column === row.column);
            const edges = hist && hist.edges ? hist.edges : null;
            const field = (key, label) => {
                const box = Kit().input({ type: "number", value: rule[key] !== undefined ? String(rule[key]) : "", label: label + " of " + row.column,
                    placeholder: edges ? short(key === "min" ? edges[0] : edges[edges.length - 1]) : label, className: "is-num" });
                box.input.step = "any";
                const take = () => {
                    const next = Object.assign({}, row.rule && !Array.isArray(row.rule) ? row.rule : {});
                    const v = box.input.value.trim();
                    if (v === "" || !isFinite(Number(v))) delete next[key]; else next[key] = Number(v);
                    row.rule = next;
                    save();
                };
                box.input.addEventListener("input", take);
                return h("label.sm-sub-num", null, h("span", null, label), box.node);
            };
            return h("div.sm-sub-cond-body", null, histogram(row),
                h("div.sm-sub-cond-line.is-range", null, field("min", "From"), field("max", "To")));
        }

        /** The column's distribution, the kept part in ink and the range marked. */
        function histogram(row) {
            const hist = ((local.preview || {}).histograms || []).find((x) => x && x.column === row.column);
            const slot = h("div.sm-sub-hist", { "data-hist": row.column });
            if (!hist || !hist.edges || !hist.total) {
                slot.classList.add("is-empty");
                slot.append(h("span", null, waiting ? "The distribution shows once SCIMAP Pro can preview." : "The distribution appears with the preview."));
                return slot;
            }
            const total = hist.total;
            const kept = hist.kept || [];
            const peak = Math.max(1, ...total);
            const W = 100 / total.length;
            const rule = row.rule && !Array.isArray(row.rule) ? row.rule : {};
            const lo = hist.edges[0];
            const hi = hist.edges[hist.edges.length - 1];
            const at = (v) => Math.max(0, Math.min(100, ((v - lo) / ((hi - lo) || 1)) * 100));
            let bars = "";
            total.forEach((t, i) => {
                const th = (t / peak) * 100;
                const kh = ((kept[i] || 0) / peak) * 100;
                bars += '<rect class="is-all" x="' + (i * W + W * 0.08).toFixed(3) + '" y="' + (100 - th).toFixed(3) + '" width="' + (W * 0.84).toFixed(3) + '" height="' + th.toFixed(3) + '"/>';
                if (kh > 0) bars += '<rect class="is-kept" x="' + (i * W + W * 0.08).toFixed(3) + '" y="' + (100 - kh).toFixed(3) + '" width="' + (W * 0.84).toFixed(3) + '" height="' + kh.toFixed(3) + '"/>';
            });
            const a = rule.min !== undefined ? at(rule.min) : 0;
            const b = rule.max !== undefined ? at(rule.max) : 100;
            const shade = (rule.min !== undefined ? '<rect class="is-out" x="0" y="0" width="' + a.toFixed(2) + '" height="100"/>' : "") +
                (rule.max !== undefined ? '<rect class="is-out" x="' + b.toFixed(2) + '" y="0" width="' + (100 - b).toFixed(2) + '" height="100"/>' : "");
            const marks = (rule.min !== undefined ? '<line x1="' + a.toFixed(2) + '" x2="' + a.toFixed(2) + '" y1="0" y2="100"/>' : "") +
                (rule.max !== undefined ? '<line x1="' + b.toFixed(2) + '" x2="' + b.toFixed(2) + '" y1="0" y2="100"/>' : "");
            slot.append(h("div.sm-sub-hist-svg", { html: '<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">' + shade + bars + marks + "</svg>" }),
                h("div.sm-sub-hist-axis", null, h("span", null, short(lo)), h("span", null, short(hi))));
            slot.setAttribute("aria-label", row.column + " from " + short(lo) + " to " + short(hi));
            return slot;
        }

        // -- right: what the conditions keep --

        function paintRight() {
            right.innerHTML = "";
            if (waiting) {
                right.append(h("div.sm-sub-card.is-waiting", null,
                    h("div.sm-sub-wait-art", { "aria-hidden": "true" }, h("span"), h("span"), h("span")),
                    C().refusal({ code: "not_available", title: "The live preview needs a newer SCIMAP Pro", message: waiting }, { ws: window.__scimap, where: "step" }),
                    h("p.sm-sub-wait-note", null, "The conditions are kept with the step, so nothing is lost: they run once SCIMAP Pro is updated.")));
                return;
            }
            if (local.error) {
                const code = local.error.code;
                right.append(h("div.sm-sub-card.is-error", null, C().refusal(local.error, { ws: window.__scimap, where: "step",
                    retry: code === "not_available" ? null : () => schedule(true) })));
                return;
            }
            const p = local.preview;
            if (!p) {
                right.append(h("div.sm-sub-card.is-loading", null, h("div.sm-sub-skel.is-big"), h("div.sm-sub-skel"), h("div.sm-sub-skel"), h("div.sm-sub-skel.is-map")));
                return;
            }
            const card = h("div.sm-sub-card");
            const share = p.total ? p.kept / p.total : 0;
            card.append(h("div.sm-sub-head", null,
                h("div.sm-sub-big", null, h("strong", { "data-tooltip": n(p.kept) + " cells" }, n(p.kept)),
                    h("span", null, " of " + n(p.total) + " cells kept"), h("span.sm-sub-share", null, " · " + pctText(share))),
                p.images_total ? h("div.sm-sub-imgs", null, icon("image", "xs"),
                    h("span", null, n(p.images_kept) + " of " + plural(p.images_total, "image"))) : null,
                h("div.sm-sub-sharebar", { role: "img", "aria-label": pctText(share) + " kept" }, h("span", { style: { width: (share * 100).toFixed(2) + "%" } }))));
            const steps = (p.steps || []).filter(Boolean);
            if (steps.length) card.append(section("Each condition", waterfall(steps, p.total)));
            const perImage = p.per_image && (p.per_image.values || []).length > 1 ? p.per_image : null;
            if (perImage) card.append(section("By image", bars(perImage.values, { kind: "image" })));
            card.append(bySection(p));
            card.append(mapSection(p));
            right.append(card);
        }

        function section(title, body, extra) {
            return h("section.sm-sub-sec", null, h("header.sm-sub-sec-head", null, h("h4", null, title), extra || null), body);
        }

        function waterfall(steps, total) {
            const list = h("ol.sm-sub-steps");
            let before = total;
            steps.forEach((s) => {
                const removed = s.removed !== undefined ? s.removed : Math.max(0, before - (s.remaining || 0));
                list.append(h("li", null,
                    h("span.sm-sub-step-what", { title: ruleWords(s.column, s.rule) }, h("code", null, s.column), h("span", null, " " + ruleShort(s.rule))),
                    h("span.sm-sub-step-bar", { "aria-hidden": "true" }, h("span", { style: { width: (total ? (s.remaining / total) * 100 : 0).toFixed(2) + "%" } })),
                    h("span.sm-sub-step-n", null, fmt.node(s.remaining), removed ? h("span.sm-sub-step-minus", null, " −" + fmt.count(removed)) : null)));
                before = s.remaining;
            });
            return list;
        }

        function bars(values, o) {
            const list = h("div.sm-sub-bars" + (o && o.kind ? ".is-" + o.kind : ""));
            const top = values.slice(0, 12);
            const peak = Math.max(1, ...top.map((v) => v.total || 0));
            top.forEach((v) => {
                const kept = v.kept || 0;
                const total = v.total || 0;
                list.append(h("div.sm-sub-bar", { "data-tooltip": n(kept) + " of " + n(total) + " cells kept" },
                    h("span.sm-sub-bar-name", { title: String(v.value) }, String(v.value)),
                    h("span.sm-sub-bar-track", { "aria-hidden": "true" },
                        h("span.is-all", { style: { width: ((total / peak) * 100).toFixed(2) + "%" } }),
                        h("span.is-kept", { style: { width: ((kept / peak) * 100).toFixed(2) + "%" } })),
                    h("span.sm-sub-bar-n", null, fmt.count(kept), h("span.sm-muted", null, " / " + fmt.count(total)))));
            });
            if (values.length > top.length) list.append(h("p.sm-sub-more", null, "and " + (values.length - top.length) + " more"));
            return list;
        }

        function bySection(p) {
            const cats = (ctx.work.columns || []).filter((c) => c.kind === "category" && c.name !== ctx.work.image_column);
            if (!cats.length) return h("span");
            const pick = Kit().select({ value: local.by || "", items: [{ value: "", label: "Nothing" }].concat(cats.map((c) => ({ value: c.name, label: c.name }))),
                empty: "Choose a column", title: "Break down by", noun: "columns", label: "Break down by", mono: true,
                onChange: (v) => { local.by = v || null; schedule(true); } });
            pick.node.classList.add("is-compact");
            const body = p.by && (p.by.values || []).length ? bars(p.by.values, { kind: "by" })
                : h("p.sm-sub-hint", null, local.by ? "No cells to break down." : "Choose a column to see what the kept cells are made of.");
            return section("By", body, pick.node);
        }

        function mapSection(p) {
            const images = ctx.work.images || [];
            const sample = p.sample;
            const chosen = local.image || (sample && sample.image) || images[0] || null;
            let picker = null;
            if (images.length > 1) {
                const pick = Kit().select({ value: chosen || "", items: images.map((v) => ({ value: v, label: v })), title: "Image", noun: "images",
                    label: "Image shown", icon: "image", onChange: (v) => { local.image = v || null; schedule(true); } });
                pick.node.classList.add("is-compact");
                picker = pick.node;
            }
            const slot = h("div.sm-sub-map");
            if (!sample || !(sample.x || []).length) {
                slot.classList.add("is-empty");
                slot.append(h("span", null, "No cell positions to draw."));
            } else {
                const canvas = h("canvas.sm-sub-canvas", { role: "img", "aria-label": "Kept cells in ink, the others in red" });
                slot.append(canvas);
                requestAnimationFrame(() => draw(canvas, sample));
            }
            const legend = h("div.sm-sub-legend", null,
                h("span.sm-sub-key.is-kept", null, h("i"), "Kept"), h("span.sm-sub-key.is-out", null, h("i"), "Left out"),
                sample && sample.of ? h("span.sm-sub-legend-n", null, sample.n < sample.of ? fmt.count(sample.n) + " of " + fmt.count(sample.of) + " cells drawn" : fmt.count(sample.n) + " cells") : null);
            return section("Where they are", h("div", null, slot, legend), picker);
        }

        function draw(canvas, sample) {
            if (!canvas.isConnected) return;
            const box = canvas.parentElement.getBoundingClientRect();
            const xs = sample.x;
            const ys = sample.y;
            let x0 = Infinity; let x1 = -Infinity; let y0 = Infinity; let y1 = -Infinity;
            for (let i = 0; i < xs.length; i += 1) {
                const x = xs[i]; const y = ys[i];
                if (x === null || y === null || !isFinite(x) || !isFinite(y)) continue;
                if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y;
            }
            if (!isFinite(x0)) return;
            const spanX = (x1 - x0) || 1;
            const spanY = (y1 - y0) || 1;
            const width = Math.max(120, box.width);
            const height = Math.max(140, Math.min(360, width * (spanY / spanX)));
            const ratio = window.devicePixelRatio || 1;
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            canvas.style.width = width + "px";
            canvas.style.height = height + "px";
            const g = canvas.getContext("2d");
            g.scale(ratio, ratio);
            const pad = 6;
            const scale = Math.min((width - 2 * pad) / spanX, (height - 2 * pad) / spanY);
            const ox = (width - spanX * scale) / 2;
            const oy = (height - spanY * scale) / 2;
            const style = getComputedStyle(canvas);
            const ink = style.getPropertyValue("--sm-ink").trim() || "#1d2939";
            const out = style.getPropertyValue("--sm-sub-out").trim() || "#e5484d";
            const r = xs.length > 12000 ? 0.9 : xs.length > 4000 ? 1.2 : 1.7;
            const kept = sample.kept || [];
            [false, true].forEach((pass) => {
                g.fillStyle = pass ? ink : out;
                g.globalAlpha = pass ? 0.85 : 0.6;
                for (let i = 0; i < xs.length; i += 1) {
                    if (Boolean(kept[i]) !== pass) continue;
                    const x = xs[i]; const y = ys[i];
                    if (x === null || y === null) continue;
                    // Image rows run down: the tissue reads as it does in the viewer.
                    g.fillRect(ox + (x - x0) * scale - r / 2, oy + (y - y0) * scale - r / 2, r, r);
                }
            });
        }

        paintLeft();
        paintRight();
        if (!waiting) schedule(true);
        return [wrap, bar];
    }

    function short(v) {
        if (v === null || v === undefined || !isFinite(v)) return "—";
        const a = Math.abs(v);
        if (a >= 10000) return fmt.count(Math.round(v));
        if (a >= 100) return String(Math.round(v));
        if (a >= 1) return String(Number(v.toFixed(2)));
        return String(Number(v.toPrecision(2)));
    }

    function pctText(share) {
        const p = share * 100;
        if (p === 0 || p === 100) return p + "%";
        if (p < 0.1) return "under 0.1%";
        return (p >= 10 ? p.toFixed(1) : p.toFixed(2)).replace(/\.?0+$/, "") + "%";
    }

    function ruleShort(rule) {
        if (Array.isArray(rule)) return rule.length === 1 ? "is " + rule[0] : "is one of " + rule.length;
        if (!rule || typeof rule !== "object") return "";
        const parts = [];
        if (rule.min !== undefined && rule.max !== undefined) parts.push(short(rule.min) + " to " + short(rule.max));
        else if (rule.min !== undefined) parts.push("at least " + short(rule.min));
        else if (rule.max !== undefined) parts.push("at most " + short(rule.max));
        if (rule.in) parts.push(rule.in.length === 1 ? "is " + rule.in[0] : "is one of " + rule.in.length);
        if (rule.not) parts.push(rule.not.length === 1 ? "not " + rule.not[0] : "not " + rule.not.length + " values");
        return parts.join(", ");
    }

    function ruleWords(column, rule) {
        if (Array.isArray(rule)) return column + ": " + rule.join(", ");
        return column + " " + ruleShort(rule);
    }

    /** A subset Check quality's QC review made: its conditions are the review's decisions, so they are changed
     *  there, not here. What it leaves out, and the way back into the review. */
    function reviewForm(cell, ctx, review) {
        const open = button("Open the QC review", { kind: "primary", icon: "shield",
            onclick: (e) => window.ScimapQc && window.ScimapQc.open(ctx.ws, review.cell, { origin: e.currentTarget }) });
        const bar = window.ScimapCells.stepBar(cell, ctx, { primary: open, next: false });
        return [h("div.sm-sub.sm-sub-review", null,
            h("p.sm-sub-review-said", null, review.words || "Made by the QC review of Check quality."),
            h("p.sm-sub-review-note", null, "Change what it leaves out in the review; Apply there updates this step.")), bar];
    }

    // -- done: what it kept, and the way onto it --------------------------------------

    function done(cell, ctx) {
        const tree = ctx.view.subsets && ctx.view.subsets.tree ? nodeOf(cell, ctx) : null;
        const eff = (cell.run || {}).effective || {};
        const made = eff.data || {};
        const entry = (ctx.view.data || []).find((d) => d.id === made.id) || {};
        const name = entry.name || made.name || "Subset";
        const sourceId = made.source || cell.data_id || "main";
        const source = (ctx.view.data || []).find((d) => d.id === sourceId) || {};
        const of = source.n_cells !== undefined && source.n_cells !== null ? source.n_cells : (sourceId === "main" ? ctx.work.n_cells : null);
        const kept = entry.n_cells;
        const imagesOf = source.n_images !== undefined && source.n_images !== null ? source.n_images
            : (sourceId === "main" ? (ctx.work.images || []).length : null);
        const imagesKept = entry.n_images !== undefined && entry.n_images !== null ? entry.n_images : null;
        const later = ctx.nb.cells.slice(ctx.index(cell.id)).filter((c) => c.tool !== "prepare" && c.data_id !== made.id);
        const conditions = eff.conditions || [];
        const share = kept !== undefined && kept !== null && of ? kept / of : null;
        const local = ctx.local(cell.id);
        // The footer: the way back to its conditions and Save data, quiet; using it below, the way on, outlined and
        // last, as View in tissue is on a finished step.
        const review = (cell.params || {}).review;
        const back = review && review.cell && window.ScimapQc ? button("Open the QC review", { kind: "quiet", icon: "shield",
            onclick: (e) => window.ScimapQc.open(ctx.ws, review.cell, { origin: e.currentTarget }) })
            : tree ? button("Open in Subsets", { kind: "quiet", icon: "filter",
                onclick: (e) => ctx.ws.openSubsets(e.currentTarget, tree.id) })
            : button("Edit filters", { kind: "quiet", icon: "pen", onclick: () => {
                local.settings = true;
                local.history = false;
                local.rows = null;
                ctx.rerender(cell.id, true);
            } });
        const keep = button("Save data…", { kind: "quiet", icon: "save", onclick: () => ctx.saveData() });
        const use = later.length ? button("Use it in the " + later.length + " step" + (later.length === 1 ? "" : "s") + " below", {
            icon: "swap", class: "sm-sub-use",
            onclick: () => Promise.all(later.map((c) => ctx.op({ op: "set_data", id: c.id, data_id: made.id }, { quiet: true })))
                .then(() => ctx.refreshView()) }) : null;
        const foot = window.ScimapCells.stepBar(cell, ctx, { quiet: [back, keep], primary: use, next: false });
        return [h("div.sm-sub-done", null,
            h("div.sm-sub-done-head", null,
                h("span.sm-sub-done-icon", { "aria-hidden": "true" }, icon("filter", "sm")),
                h("div.sm-sub-done-text", null,
                    h("strong", null, name),
                    h("span", null, kept !== undefined && kept !== null ? fmt.node(kept, "cell") : null,
                        of ? " of " + fmt.count(of) + " in " + (source.name || "All cells") : "",
                        share !== null ? " · " + pctText(share) : "",
                        imagesKept !== null ? " · " + (imagesOf ? fmt.count(imagesKept) + " of " + plural(imagesOf, "image") : plural(imagesKept, "image")) : "",
                        entry.saved ? " · saved" : " · in the notebook's folder until you save it"))),
            conditions.length ? h("div.sm-sub-chips.is-conds", null, conditions.map((t) => h("span.sm-sub-chip", null, t))) : null), foot];
    }

    return { form, done, count, preview };
})();
