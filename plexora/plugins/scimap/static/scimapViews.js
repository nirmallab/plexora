// The views of a step's result: one bar on every plot, the same controls on
// every tool, a click on a mark to drill down.
//
// A step's run stores its result once; every view here is a different
// `scimappro.pl` call reading it (server/views.py), so switching a view or
// narrowing it never runs the analysis again. A step shows one to three
// panels; each has a view and its settings (`opts`), kept with the notebook as
// display settings (`set_views`), which never mark a result outdated.
//
// The bar over a plot holds its title, what it is narrowed to (a chip that
// clears) and three quiet tools: Customize (the sidebar, scimapInspector.js),
// fullscreen and a menu (download, reset, remove). The view itself is chosen
// in the sidebar's cards, or with keys 1-4; every setting is there too, and
// the sidebar reads and writes the same state here.
window.ScimapViews = (function () {
    "use strict";

    const { h, icon, iconButton } = window.ScimapDom;

    // Views that need the row to themselves.
    const WIDE = new Set(["heatmap", "dotplot", "embedding", "overlay", "markers", "correlation", "ranked", "ranked_dots", "ranked_heat",
        "related"]);

    const steps = new Map(); // cellId -> {cell, run, ctx, catalogue, panels, hooks, grid}
    const drawn = new Map(); // view key -> Promise<entry>
    const blocks = new Map(); // cellId/panelId -> {block, bar, caption, host, token}
    const watchers = new Set();
    const saving = new Map();
    let selected = null;
    let picking = false;
    let drillAnchor = null;

    // Settings the page applies to a drawn plot itself (no redraw), so they
    // are not part of what was drawn. The colour map: the page's scatter
    // repaints itself; the download reads it from the view's settings.
    const LOCAL = new Set(["points", "cmap", "mask", "show"]);
    // Related clusters' cut and the person's changes to it: the page redraws them itself (scimapRelated.js).
    ["cut", "apart", "joined", "group_names", "prior"].forEach((k) => LOCAL.add(k));

    function stable(opts) {
        const out = {};
        Object.keys(opts || {}).sort().forEach((k) => {
            if (LOCAL.has(k)) return;
            const v = opts[k];
            if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length)) return;
            out[k] = v;
        });
        return JSON.stringify(out);
    }

    /** Find markers' panels: each group's title says its suggested name after the id, muted, and the top
     *  suggestions on hover (Clustering's names, ScimapUi.names). The cached figure is left as it is. */
    function withNames(s, entry) {
        const N = window.ScimapUi && window.ScimapUi.names;
        const source = (((s.run || {}).effective || {}).inputs || {}).source;
        const layout = entry && entry.figure && entry.figure.layout;
        const data = s.cell.data_id || "main";
        if (!N || s.cell.tool !== "markers" || !source || !N.has(source, data) || !layout || !(layout.annotations || []).length) return entry;
        const nameOf = N.of(source, data);
        const cut = (t) => (t.length > 24 ? t.slice(0, 23) + "…" : t);
        const conf = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(2));
        const annotations = layout.annotations.map((a) => {
            const m = /^<b>(.+)<\/b>$/.exec(String(a.text || ""));
            const rec = m ? nameOf(m[1]) : null;
            if (!rec || !rec.name) return a;
            const top = (rec.top || []).slice(0, 3).map(([n, c]) => n + "  " + conf(c));
            return Object.assign({}, a, {
                text: a.text + ' <span style="color:#98a2b3;font-weight:400">(' + cut(rec.name) + ")</span>",
                hovertext: top.concat(rec.note ? [rec.note] : [], [N.INFERRED]).join("<br>"),
                hoverlabel: { bgcolor: "#ffffff", bordercolor: "#e2e6ed", font: { color: "#1d2939", size: 11 } } });
        });
        return Object.assign({}, entry, { figure: Object.assign({}, entry.figure, { layout: Object.assign({}, layout, { annotations }) }) });
    }

    function viewKey(cellId, runId, view, opts) {
        return cellId + ":" + runId + ":" + view + ":" + stable(opts);
    }

    function notify() {
        watchers.forEach((fn) => { try { fn(); } catch (_) { /* a watcher's own problem */ } });
    }

    // -- state -------------------------------------------------------------

    function seed(cell, run, ctx, figs, hooks) {
        let s = steps.get(cell.id);
        const catalogue = (figs && figs.catalogue) || (s && s.catalogue) || { views: [], controls: {}, max_panels: 3 };
        if (!s || s.runId !== run.run_id) {
            const panels = ((figs && figs.figures) || []).map((f) => ({ id: f.name, view: f.view, opts: Object.assign({}, f.opts || {}) }));
            s = { runId: run.run_id, panels };
            steps.set(cell.id, s);
        }
        ((figs && figs.figures) || []).forEach((f) => {
            const k = viewKey(cell.id, run.run_id, f.view, f.opts || {});
            if (!drawn.has(k) && !f.needs_compute) drawn.set(k, Promise.resolve(f));
            // A tissue plot drawn with no image named shows the first image:
            // the same figure as the one the image picker names first.
            const view = (catalogue.views || []).find((v) => v.id === f.view);
            const first = ((catalogue.controls || {}).image || {}).choices;
            if (view && (view.controls || []).includes("image") && !(f.opts || {}).image && first && first.length && !f.needs_compute) {
                const named = viewKey(cell.id, run.run_id, f.view, Object.assign({}, f.opts || {}, { image: first[0] }));
                if (!drawn.has(named)) drawn.set(named, Promise.resolve(f));
            }
        });
        Object.assign(s, { cell, run, ctx, hooks: hooks || {}, catalogue });
        return s;
    }

    function step(cellId) { return steps.get(cellId) || null; }

    function panelOf(s, panelId) { return s && s.panels.find((p) => p.id === panelId); }

    function viewOf(s, viewId) {
        return (s.catalogue.views || []).find((v) => v.id === viewId) || { id: viewId, name: viewId, controls: [], quick: [], axes: {}, actions: [] };
    }

    function control(s, key) { return (s.catalogue.controls || {})[key] || null; }

    // The notebook's one current image (scimapImagePick.js) stands in for a
    // view's own `image` setting: every tissue plot shows the same image, and
    // changing it in one changes it in all.
    function drawOpts(s, p) {
        const pick = window.ScimapImagePick;
        const view = viewOf(s, p.view);
        if (!pick || !(view.controls || []).includes("image")) return p.opts;
        const c = control(s, "image");
        const image = pick.get();
        if (!image || !c || !(c.choices || []).includes(image)) return p.opts;
        return Object.assign({}, p.opts, { image });
    }

    let watchingImage = false;

    function watchImage() {
        if (watchingImage || !window.ScimapImagePick) return;
        watchingImage = true;
        window.ScimapImagePick.watch(() => {
            for (const [k, reg] of Array.from(blocks.entries())) {
                const [cellId, panelId] = k.split("/");
                const s = step(cellId);
                const p = panelOf(s, panelId);
                if (!s || !p || !reg.block.isConnected) continue;
                if ((viewOf(s, p.view).controls || []).includes("image")) paint(s, p, reg);
            }
            notify();
        });
    }

    // What a "one" control shows when it is not set: what the server draws.
    function effective(s, p, key) {
        const c = control(s, key);
        const value = key === "image" ? drawOpts(s, p).image : p.opts[key];
        if (value !== undefined && value !== null && value !== "") return value;
        const view = viewOf(s, p.view);
        if (view.defaults && view.defaults[key] !== undefined) return view.defaults[key];
        if (!c) return null;
        if (c.type === "segment") return c.choices[0] && c.choices[0].value;
        if (c.type === "toggle") return false;
        if (c.type === "range") return c.min;
        if (key === "markerB") return c.choices[1] || c.choices[0] || null;
        return c.choices[0] !== undefined ? c.choices[0] : null;
    }

    // A multi control's value: what is set, else what the view draws by
    // default (a violin's first three markers), else every choice (null).
    function valueOf(s, p, key) {
        if (p.opts[key] !== undefined) return p.opts[key];
        const d = viewOf(s, p.view).defaults || {};
        return d[key] !== undefined ? d[key] : null;
    }

    function choiceLabel(c, value) {
        if (c.labels && c.labels[value] !== undefined) return c.labels[value];
        return value === "" || value === null || value === undefined ? "—" : String(value);
    }

    function multiText(c, value) {
        const all = c.choices.length;
        if (!value || !value.length || value.length === all) return "All " + all;
        if (value.length <= 2) return value.join(", ");
        return value.length + " of " + all;
    }

    // -- changes -----------------------------------------------------------

    function save(s) {
        clearTimeout(saving.get(s.cell.id));
        saving.set(s.cell.id, setTimeout(() => {
            saving.delete(s.cell.id);
            s.ctx.op({ op: "set_views", id: s.cell.id, views: s.panels.map((p) => ({ id: p.id, view: p.view, opts: p.opts })) }, { quiet: true });
        }, 450));
    }

    function update(cellId, panelId, patch) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!p) return;
        const wasView = p.view;
        if (patch.view) p.view = patch.view;
        if (patch.opts) p.opts = patch.opts;
        save(s);
        const kind = (v) => viewOf(s, v).kind;
        if (wasView !== p.view && (kind(wasView) === "embedding" || kind(p.view) === "embedding" ||
            WIDE.has(wasView) !== WIDE.has(p.view))) paintGrid(cellId);
        else repaint(cellId, panelId);
        notify();
    }

    function setView(cellId, panelId, viewId) {
        update(cellId, panelId, { view: viewId });
    }

    /** One step's view with these settings, in one change: the panel already on it, else the first.
     *  False when the step does not offer the view (or is not drawn yet). */
    function show(cellId, viewId, opts) {
        const s = step(cellId);
        if (!s || !s.panels.length || !(s.catalogue.views || []).some((v) => v.id === viewId)) return false;
        const p = s.panels.find((x) => x.view === viewId) || s.panels[0];
        update(cellId, p.id, { view: viewId, opts: Object.assign({}, p.view === viewId ? p.opts : {}, opts || {}) });
        return true;
    }

    function setOpt(cellId, panelId, key, value) {
        const p = panelOf(step(cellId), panelId);
        if (!p) return;
        if (key === "image" && window.ScimapImagePick) {
            // One image for the whole notebook: every tissue plot follows.
            window.ScimapImagePick.set(value);
            return;
        }
        const opts = Object.assign({}, p.opts);
        if (value === null || value === undefined || (Array.isArray(value) && !value.length)) delete opts[key];
        else opts[key] = value;
        if (LOCAL.has(key)) {
            // Point size: the drawn plot is resized in place, then kept.
            const s = step(cellId);
            p.opts = opts;
            save(s);
            const reg = blocks.get(cellId + "/" + panelId);
            const div = key === "points" && reg && reg.host.querySelector(".sm-plotly");
            if (div) applyPoints(div, Number(opts.points) || 1);
            // An Image overlay's mask or layers: a repaint of the map on the page, no new figure.
            const embed = (key === "mask" || key === "show") && s.embeds && s.embeds[panelId];
            if (embed && embed.setOverlayOpt) embed.setOverlayOpt(key, value === undefined ? null : value, true);
            notify();
            return;
        }
        update(cellId, panelId, { opts });
    }

    /** Several of a view's own settings at once, kept with the notebook and never redrawn here (Related
     *  clusters' cut, the clusters kept apart or added, the names typed): the view repaints itself. An empty
     *  value is removed. */
    function keep(cellId, panelId, patch) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!p) return;
        const opts = Object.assign({}, p.opts);
        Object.entries(patch || {}).forEach(([k, v]) => {
            const empty = v === null || v === undefined || (Array.isArray(v) && !v.length) ||
                (typeof v === "object" && !Array.isArray(v) && !Object.keys(v).length);
            if (empty) delete opts[k];
            else opts[k] = v;
        });
        p.opts = opts;
        save(s);
        notify();
    }

    // Every marker size of a plot times `factor`, from the sizes it was drawn
    // with (a dot plot's sizes carry its data, so they scale, never reset).
    function applyPoints(div, factor) {
        if (!window.Plotly || !div.data) return;
        if (!div.__smBase) {
            // plotly's own decoded copy: a figure's sizes may arrive as base64
            // typed arrays ({dtype, bdata}), which only _fullData has unpacked.
            const full = new Map((div._fullData || []).map((t) => [t.index, t]));
            div.__smBase = div.data.map((t, i) => {
                const f = full.get(i);
                const size = f && f.marker ? f.marker.size : t.marker && t.marker.size;
                if (size === undefined || size === null) return null;
                if (ArrayBuffer.isView(size) || Array.isArray(size)) return Array.from(size, Number);
                return typeof size === "number" && isFinite(size) ? size : null;
            });
        }
        const sizes = [];
        const index = [];
        div.__smBase.forEach((base, i) => {
            if (base === null) return;
            index.push(i);
            sizes.push(Array.isArray(base) ? base.map((v) => v * factor) : base * factor);
        });
        if (index.length && div.__smFactor !== factor) {
            div.__smFactor = factor;
            window.Plotly.restyle(div, { "marker.size": sizes }, index);
        }
    }

    function hasPoints(div) {
        // A legend-only marker (x: [null], the interaction matrix's grey "p ≥ 0.05" key) draws no point.
        const drawn = (a) => !a || typeof a.length !== "number" || Array.prototype.some.call(a, (v) => v !== null && v !== undefined);
        return (div.data || []).some((t) => (t.type === "scatter" || t.type === "scattergl") &&
            String(t.mode || "markers").includes("markers") && drawn(t.x));
    }

    function isMap(div) {
        const fl = div._fullLayout;
        return Boolean(hasPoints(div) && fl && fl.yaxis && fl.xaxis && (fl.yaxis.scaleanchor === "x" || fl.xaxis.scaleanchor === "y"));
    }

    // Zoom about the middle, eased over a few frames.
    function zoomBy(div, f) {
        const fl = div._fullLayout;
        if (!fl || !window.Plotly) return;
        const xr = fl.xaxis.range.slice();
        const yr = fl.yaxis.range.slice();
        const cx = (xr[0] + xr[1]) / 2;
        const cy = (yr[0] + yr[1]) / 2;
        const tx = [cx - (xr[1] - xr[0]) / 2 / f, cx + (xr[1] - xr[0]) / 2 / f];
        const ty = [cy - (yr[1] - yr[0]) / 2 / f, cy + (yr[1] - yr[0]) / 2 / f];
        const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
        const frames = reduce ? 1 : 6;
        let k = 0;
        const step = () => {
            k += 1;
            const t = k / frames;
            const e = 1 - Math.pow(1 - t, 3);
            const mix = (a, b) => [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e];
            window.Plotly.relayout(div, { "xaxis.range": mix(xr, tx), "yaxis.range": mix(yr, ty) }).then(() => {
                if (k < frames) requestAnimationFrame(step);
            });
        };
        step();
    }

    // The tools inside a plot of points, as the UMAP has them: zoom and fit
    // on a map, a point-size slider on every plot of points.
    function plotTools(s, p, reg, div) {
        const old = reg.host.querySelector(".sm-plot-tools");
        if (old) old.remove();
        if (!hasPoints(div)) {
            if (reg.host.classList.contains("has-tools")) {
                reg.host.classList.remove("has-tools");
                window.ScimapFigures.refit(div);
            }
            return;
        }
        const map = isMap(div);
        const tool = (name, tip, onclick) => h("button.sm-plot-tool", { type: "button", "aria-label": tip.split("  ")[0],
            "data-tooltip": tip, "data-tooltip-align": "right", onclick }, icon(name, "sm"));
        const size = tool("sizes", "Point size", (e) => sizePop(e.currentTarget, s, p));
        const tools = map ? [
            tool("plus", "Zoom in", () => zoomBy(div, 1.5)),
            tool("minus", "Zoom out", () => zoomBy(div, 1 / 1.5)),
            tool("fit", "Fit  ·  double-click", () => window.Plotly.relayout(div, { "xaxis.autorange": true, "yaxis.autorange": true })),
            size,
        ] : [size];
        const bar = h("div.sm-plot-tools", { role: "toolbar", "aria-label": "Plot tools" }, tools);
        reg.host.append(bar);
        // The tools keep a strip of their own beside the figure, so they
        // never sit on the data, a legend or a color bar.
        if (!reg.host.classList.contains("has-tools")) {
            reg.host.classList.add("has-tools");
            window.ScimapFigures.refit(div);
        }
    }

    function sizePop(anchor, s, p) {
        const mount = h("div.sm-plot-size-slider");
        const node = h("div.sm-plot-size", { role: "dialog", "aria-label": "Point size" },
            h("div.sm-ui-pop-head", null, h("strong", null, "Point size")), mount);
        const value = Number(p.opts.points) || 1;
        const put = (v) => setOpt(s.cell.id, p.id, "points", Math.round(Number(v) * 10) / 10);
        if (typeof window.PlexoraSlider === "function") {
            // The popover's head names it: the slider's name is for screen readers only, not a second label.
            new window.PlexoraSlider(mount, { min: 0.2, max: 4, step: 0.1, value, unit: "×", ariaLabel: "Point size",
                onInput: put, onChange: put });
        } else {
            mount.append(h("input", { type: "range", min: 0.2, max: 4, step: 0.1, value, "aria-label": "Point size",
                oninput: (e) => put(e.target.value) }));
        }
        window.ScimapUi.float(anchor, node, { width: 240, align: "end" });
    }

    function reset(cellId, panelId) {
        update(cellId, panelId, { opts: {} });
    }

    function add(cellId) {
        const s = step(cellId);
        if (!s || s.panels.length >= (s.catalogue.max_panels || 3)) return;
        const shown = new Set(s.panels.map((p) => p.view));
        const next = (s.catalogue.views || []).find((v) => !shown.has(v.id)) || s.catalogue.views[0];
        if (!next) return;
        const id = "p" + Math.random().toString(36).slice(2, 7);
        s.panels.push({ id, view: next.id, opts: {} });
        save(s);
        paintGrid(cellId);
        select(cellId, id);
    }

    function remove(cellId, panelId) {
        const s = step(cellId);
        if (!s || s.panels.length < 2) return;
        s.panels = s.panels.filter((p) => p.id !== panelId);
        blocks.delete(cellId + "/" + panelId);
        save(s);
        if (selected && selected.cellId === cellId && selected.panelId === panelId) selected = { cellId, panelId: s.panels[0].id };
        paintGrid(cellId);
        notify();
    }

    function select(cellId, panelId) {
        const same = selected && selected.cellId === cellId && selected.panelId === panelId;
        selected = { cellId, panelId };
        markSelected();
        if (!same) notify();
    }

    function setPicking(on) {
        picking = Boolean(on);
        markSelected();
    }

    function markSelected() {
        for (const [k, reg] of blocks) {
            const [cellId, panelId] = k.split("/");
            const on = Boolean(selected && selected.cellId === cellId && selected.panelId === panelId);
            reg.block.classList.toggle("is-picked", on && picking);
            const btn = reg.block.querySelector(".sm-view-customize");
            if (btn) {
                btn.classList.toggle("is-on", on && picking);
                btn.setAttribute("aria-pressed", String(on && picking));
            }
        }
    }

    // -- drawing -----------------------------------------------------------

    function fetchEntry(s, p, compute) {
        const opts = drawOpts(s, p);
        const k = viewKey(s.cell.id, s.run.run_id, p.view, opts);
        if (!drawn.has(k) || compute) {
            const promise = s.ctx.drawView(s.cell.id, p.view, opts, compute);
            drawn.set(k, promise);
            promise.then((entry) => { if (entry && (entry.needs_compute || entry.error)) drawn.delete(k); })
                .catch(() => drawn.delete(k));
        }
        return drawn.get(k);
    }

    // Every panel of one step, in a row that wraps; a panel's menu adds one.
    function grid(cell, ctx, run, figs, hooks) {
        watchImage();
        const s = seed(cell, run, ctx, figs, hooks);
        s.grid = h("div.sm-figures.sm-views");
        s.row = h("div.sm-views-row", null, s.grid);
        paintGrid(cell.id);
        // Nothing chosen yet: the sidebar may be waiting on this step's plots
        // (a step chosen before it ran, C6).
        if (!selected) notify();
        return s.row;
    }

    function paintGrid(cellId) {
        const s = step(cellId);
        if (!s || !s.grid) return;
        for (const k of Array.from(blocks.keys())) if (k.indexOf(cellId + "/") === 0) blocks.delete(k);
        s.grid.textContent = "";
        // Two plots that each fit half the row sit side by side from 720 px
        // and stack below it (the container query in scimap.css): a quality
        // step's bars beside its map, not one under the other.
        s.grid.classList.toggle("is-pair", twin(s) || (s.panels.length === 2 &&
            !s.panels.some((p) => WIDE.has(p.view) || viewOf(s, p.view).kind === "embedding")));
        s.panels.forEach((p) => s.grid.append(panelBlock(s, p)));
        markSelected();
    }

    // Batch correction's two plots, Before and After: side by side, each titled, anything else (the measures) a
    // full row under them.
    function twin(s) {
        return s.panels.some((p) => p.view === "before") && s.panels.some((p) => p.view === "after");
    }

    function panelBlock(s, p) {
        const block = h("figure.sm-figure.sm-view", { "data-panel": p.id });
        // One line over the plot: its title (the view is chosen in the
        // sidebar's cards, so the bar does not repeat it), what it is
        // narrowed to, and three quiet tools.
        const caption = h("figcaption.sm-view-title");
        const chipsHost = h("div.sm-view-chips");
        const toolsHost = h("span.sm-view-tools");
        // A tissue plot's image picker, at the bar's left (scimapImagePick.js).
        const pickHost = h("span.sm-view-pick", { hidden: true });
        const bar = h("div.sm-view-bar", null, pickHost, caption, chipsHost, toolsHost);
        const host = h("div.sm-figure-plot");
        // What the drawn view cannot show, said over it (Significant only with no pair below the cut).
        const notice = h("p.sm-view-notice", { hidden: true, role: "status" });
        block.append(bar, notice, host);
        block.addEventListener("pointerdown", () => select(s.cell.id, p.id));
        const reg = { block, bar, caption, notice, chipsHost, toolsHost, pickHost, host, token: 0 };
        blocks.set(s.cell.id + "/" + p.id, reg);
        paint(s, p, reg);
        return block;
    }

    function repaint(cellId, panelId) {
        const s = step(cellId);
        const reg = blocks.get(cellId + "/" + panelId);
        const p = panelOf(s, panelId);
        if (!s || !reg || !p) return;
        paint(s, p, reg);
        markSelected();
    }

    function paint(s, p, reg) {
        const view = viewOf(s, p.view);
        const one = s.panels.length === 1;
        const paired = twin(s) && (p.view === "before" || p.view === "after");
        reg.block.classList.toggle("is-wide", one || WIDE.has(p.view) || (twin(s) && !paired));
        reg.block.classList.toggle("is-twin", paired);
        reg.block.classList.toggle("is-embedding", view.kind === "embedding");
        paintBar(s, p, reg);
        paintPlot(s, p, reg);
    }

    // What a view is narrowed to, one chip each that opens its list or clears
    // it. A view showing everything has no chips: its controls are in the
    // sidebar.
    function chips(s, p) {
        const view = viewOf(s, p.view);
        const out = [];
        (view.controls || []).forEach((k) => {
            const c = control(s, k);
            const v = p.opts[k];
            if (!c || c.type !== "multi" || !Array.isArray(v) || !v.length || v.length >= c.choices.length) return;
            out.push(h("span.sm-vfocus", null,
                h("button.sm-vfocus-body", { type: "button", "data-sm-opt": s.cell.id + "/" + p.id + "/" + k,
                    "aria-haspopup": "dialog", "data-tooltip": "Change what " + c.label.toLowerCase() + " shows",
                    onclick: (e) => multiPicker(e.currentTarget, s, p, k) }, h("em", null, c.label), " ", multiText(c, v)),
                h("button.sm-vfocus-x", { type: "button", "aria-label": c.defaulted ? "Back to the default " + (c.noun || "values")
                    : "Show every " + (c.noun || "value").replace(/s$/, ""),
                    "data-tooltip": c.defaulted ? "Back to the default" : "Show all", onclick: () => setOpt(s.cell.id, p.id, k, null) }, icon("x", "xs"))));
        });
        return out;
    }

    function paintBar(s, p, reg) {
        const view = viewOf(s, p.view);
        reg.chipsHost.textContent = "";
        reg.toolsHost.textContent = "";
        reg.bar.hidden = view.kind === "embedding";
        if (view.kind === "embedding") return;
        reg.pickHost.textContent = "";
        const imageControl = (view.controls || []).includes("image") && control(s, "image");
        const picker = imageControl && window.ScimapImagePick
            ? window.ScimapImagePick.control({ choices: imageControl.choices }) : null;
        if (picker) reg.pickHost.append(picker);
        reg.pickHost.hidden = !picker;
        reg.chipsHost.append(...chips(s, p), ...quickSegments(s, p));
        reg.chipsHost.hidden = !reg.chipsHost.childNodes.length;
        reg.toolsHost.append(...tools(s, p, reg));
    }

    // A view's quick two-way switch (a distance's Linear / Log) on the plot's own bar, the same setting as the
    // sidebar's. Only segment controls show here: a view's other quick controls stay in the sidebar.
    function quickSegments(s, p) {
        const view = viewOf(s, p.view);
        return (view.quick || []).map((k) => {
            const c = control(s, k);
            if (!c || c.type !== "segment" || !(view.controls || []).includes(k) || !window.ScimapUi) return null;
            const seg = window.ScimapUi.segmented({ label: c.label, className: "sm-view-quick",
                choices: c.choices.map((x) => ({ value: x.value, label: x.label })),
                value: effective(s, p, k), onChange: (v) => setOpt(s.cell.id, p.id, k, v) });
            return seg.node;
        }).filter(Boolean);
    }

    function tools(s, p, reg) {
        const view = viewOf(s, p.view);
        const out = [customizeButton(s, p), quiet(iconButton("full", "Fullscreen", () => fullscreen(reg)), "Fullscreen")];
        // How to read this (C7): opens in the sidebar, beside the plot (PR-7).
        if (view.how_to_read) {
            const read = iconButton("book", "How to read this", (e) => {
                e.stopPropagation();
                select(s.cell.id, p.id);
                s.ctx.inspect(s.cell.id, p.id, "read");
            });
            read.classList.add("sm-view-read");
            out.unshift(quiet(read, "How to read this"));
        }
        const more = iconButton("dots", "More for this view", (e) => {
            const anchor = e.currentTarget;
            const items = [];
            if (s.panels.length < (s.catalogue.max_panels || 3) && (s.catalogue.views || []).length > 1) {
                items.push({ label: "Add a view beside", icon: "plus", onSelect: () => add(s.cell.id) });
            }
            if (view.kind !== "table" && view.kind !== "related") items.push({ label: "Download…", icon: "download", onSelect: () => download(anchor, s, p) });
            items.push({ label: "Reset this view", icon: "undo", disabled: !Object.keys(p.opts || {}).length, onSelect: () => reset(s.cell.id, p.id) });
            if (s.panels.length > 1) items.push({ label: "Remove this view", icon: "x", onSelect: () => remove(s.cell.id, p.id) });
            s.ctx.menu(anchor, items);
        });
        out.push(quiet(more, "More"));
        return out;
    }

    // Core's fast tooltip in place of the slow native one.
    function quiet(b, tip) {
        b.removeAttribute("title");
        b.setAttribute("data-tooltip", tip);
        return b;
    }

    function customizeButton(s, p) {
        const b = iconButton("sliders", "Customize", (e) => {
            e.stopPropagation();
            select(s.cell.id, p.id);
            s.ctx.inspect(s.cell.id, p.id);
        });
        b.classList.add("sm-view-customize");
        return quiet(b, "Customize  ]");
    }

    /** A `{columns, rows}` table, numbers right-aligned, an empty cell as a dash. */
    function rowsTable(table) {
        const fmt = (v) => v === null || v === undefined ? "—" : typeof v === "number" ? v.toLocaleString(undefined, { maximumFractionDigits: 1 }) : String(v);
        const head = h("tr", null, table.columns.map((c) => h("th" + (c.num ? ".is-num" : ""), null, c.label)));
        const body = h("tbody", null, table.rows.map((r) => h("tr", null,
            r.map((v, i) => h("td" + (table.columns[i] && table.columns[i].num ? ".is-num" : ""), null, fmt(v))))));
        return h("div.sm-plain-scroll", null, h("table.sm-table", null, h("thead", null, head), body));
    }

    function caption(reg, title, note, extra) {
        reg.caption.textContent = "";
        if (reg.notice) { reg.notice.hidden = true; reg.notice.textContent = ""; }
        if (!title) return;
        reg.caption.append(h("b", null, title));
        if (note) reg.caption.append(h("span", { "data-tooltip": note.length > 60 ? note : null }, note));
        if (extra) reg.caption.append(extra);
    }

    // Many features (D4): the plot shows the top of each group and says so;
    // "Show all" puts every feature back, and the way back is beside it.
    function topSwitch(s, p, entry) {
        const view = viewOf(s, p.view);
        if (!(view.controls || []).includes("all")) return null;
        if (entry.top) {
            return h("button.sm-btn-link.sm-view-all", { type: "button",
                onclick: () => setOpt(s.cell.id, p.id, "all", true) }, "Show all");
        }
        if (p.opts.all) {
            const n = Number(p.opts.top) || (view.defaults && view.defaults.top) || 5;
            return h("button.sm-btn-link.sm-view-all", { type: "button",
                onclick: () => setOpt(s.cell.id, p.id, "all", null) }, "Top " + n + " of each group");
        }
        return null;
    }

    /** A Top markers view's settings: its defaults, the panel's own, and the display its card stands for (a
     *  display saved before the cards were split never wins over the card). */
    function markerOpts(view, p) {
        return Object.assign({}, view.defaults || {}, p.opts || {}, { display: (view.defaults || {}).display || "bars" });
    }

    function paintPlot(s, p, reg) {
        const view = viewOf(s, p.view);
        const host = reg.host;
        const token = ++reg.token;
        const held = host.offsetHeight;
        if (held) host.style.minHeight = held + "px";
        if (view.kind === "table") {
            host.textContent = "";
            host.style.minHeight = "";
            caption(reg, view.name === "Table" ? "The numbers" : view.name, "");
            host.append(h("div.sm-view-table", null, s.hooks.table ? s.hooks.table() : h("p.sm-figure-error", null, "No table for this step.")));
            return;
        }
        if (view.kind === "markers") {
            // Find markers' Top markers (scimapMarkers.js): drawn here from the step's summary, so a change of
            // display or setting is applied at once and nothing is asked of the server.
            host.style.minHeight = "";
            caption(reg, view.name, "");
            const node = s.hooks.markers && window.ScimapMarkers
                ? s.hooks.markers(markerOpts(view, p), s.cell.id + "/" + p.id) : null;
            host.textContent = "";
            host.append(node || h("p.sm-figure-error", null, "No ranking for this step."));
            return;
        }
        if (view.kind === "related") {
            // Related clusters (scimapRelated.js): the server sends the cluster means and the tree; the cut, the
            // groups and the merges are drawn and kept here.
            if (!host.firstChild) host.append(h("p.sm-figure-wait", null, "Reading…"));
            fetchEntry(s, p).then((entry) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.style.minHeight = "";
                if (!entry || entry.error || !entry.related || !s.hooks.related) {
                    host.append(h("p.sm-figure-error", null, (entry && entry.error) || "Related clusters cannot be drawn for this step."));
                    return;
                }
                // The default markers are known once read: the sidebar's Markers shows them as the default.
                view.defaults = Object.assign({}, view.defaults || {}, { related_markers: entry.related.default });
                caption(reg, entry.title || view.name, entry.related.reads ? "Means of " + entry.related.reads : "");
                host.append(s.hooks.related({ payload: entry.related, opts: p.opts,
                    keep: (patch) => keep(s.cell.id, p.id, patch) }));
                notify();
            }).catch((err) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.append(h("p.sm-figure-error", null, err.message));
            });
            return;
        }
        if (view.kind === "rows") {
            // WP30 (BIOLOGIST-09): numbers the server reads from SCIMAP Pro, one row per image and group.
            if (!host.firstChild) host.append(h("p.sm-figure-wait", null, "Reading…"));
            fetchEntry(s, p).then((entry) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.style.minHeight = "";
                if (!entry || entry.error || !entry.table) {
                    host.append(h("p.sm-figure-error", null, (entry && entry.error) || "No table for this view."));
                    return;
                }
                caption(reg, entry.title, "");
                host.append(h("div.sm-view-table", null, rowsTable(entry.table)));
            }).catch((err) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.append(h("p.sm-figure-error", null, err.message));
            });
            return;
        }
        if (view.kind === "embedding") {
            host.style.minHeight = "";
            if (s.hooks.embedding && p.view === "embedding") {
                caption(reg, "", "");
                host.textContent = "";
                // The UMAP's colour map is kept with its panel, as a tissue map's is.
                s.hooks.embedding(host, { leading: null, trailing: [customizeButton(s, p)], cmap: p.opts.cmap || null,
                    onCmap: (name) => setOpt(s.cell.id, p.id, "cmap", name) });
                return;
            }
            // Every other scatter (tissue maps, PCA) is the same WebGL scatter
            // over every cell, from the view spec the download draws (C5, A9b).
            fetchEntry(s, p).then((entry) => {
                if (token !== reg.token) return;
                if (!entry || entry.error || !entry.scatter) {
                    host.textContent = "";
                    host.append(h("p.sm-figure-error", null, (entry && entry.error) || "This view cannot be drawn."));
                    return;
                }
                caption(reg, entry.title, "");
                mountScatter(s, p, reg, entry);
            }).catch((err) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.append(h("p.sm-figure-error", null, err.message));
            });
            return;
        }
        if (!host.firstChild) host.append(h("p.sm-figure-wait", null, "Drawing…"));
        fetchEntry(s, p).then((entry) => {
            if (token !== reg.token) return;
            render(s, p, reg, entry);
        }).catch((err) => {
            if (token !== reg.token) return;
            host.textContent = "";
            host.style.minHeight = "";
            host.append(h("p.sm-figure-error", null, err.message));
        });
    }

    // One scatter per panel, kept across repaints; a new spec (another image,
    // colour or point size) is handed to the one already drawn.
    function mountScatter(s, p, reg, entry) {
        const host = reg.host;
        Array.from(host.childNodes).forEach((n) => { if (!(n.classList && n.classList.contains("sm-emb"))) n.remove(); });
        const view = viewOf(s, p.view);
        const owns = (k) => (view.controls || []).includes(k);
        // The colour map is the page's setting (LOCAL): a drawn spec kept from
        // before it changed must not put the old one back.
        const scatter = Object.assign({}, entry.scatter, { cmap: p.opts.cmap || null });
        // An Image overlay's mask and layers are kept on the page (LOCAL): a spec drawn before they changed keeps
        // the ones chosen since.
        if (scatter.overlay) {
            scatter.overlay = Object.assign({}, scatter.overlay);
            if (p.opts.mask) scatter.overlay.mask = p.opts.mask;
            if (p.opts.show) scatter.overlay.show = p.opts.show;
        }
        const embed = window.ScimapEmbed.mount(host, s.cell.id + ":" + s.run.run_id + ":" + p.id, {
            notebookId: s.ctx.nb.id, cell: s.cell.id, theme: "light", scatter,
            // Which of the pair this is, a tag the eye finds first: Before grey, After tinted.
            leading: twin(s) && (p.view === "before" || p.view === "after")
                ? h("span.sm-emb-twin.is-" + p.view, null, p.view === "before" ? "Before correction" : "After correction") : null,
            trailing: [customizeButton(s, p)], legendExtras: quickSegments(s, p),
            onAnnotate: () => s.ctx.inspect(s.cell.id, p.id, "annotate"),
            // A colour, point size or colour map chosen on the plot is the
            // view's: the download draws it too.
            onColor: (column) => { if (owns("color")) setOpt(s.cell.id, p.id, "color", column); },
            onPoints: (value) => { if (owns("points")) setOpt(s.cell.id, p.id, "points", value); },
            onCmap: (name) => setOpt(s.cell.id, p.id, "cmap", name),
            onOverlay: (key, value) => setOpt(s.cell.id, p.id, key, value),
            onViewInTissue: () => s.ctx.viewInViewer && s.ctx.viewInViewer(s.cell.id, {}),
            onLabeled: () => s.ctx.refreshView && s.ctx.refreshView(),
            download: (anchor) => download(anchor, s, p),
        });
        s.embeds = s.embeds || {};
        const fresh = s.embeds[p.id] !== embed;
        s.embeds[p.id] = embed;
        // The sidebar may have been drawn before this plot was: it takes the plot's Color by now.
        if (fresh) notify();
    }

    function render(s, p, reg, entry) {
        const host = reg.host;
        const done = () => requestAnimationFrame(() => { host.style.minHeight = ""; });
        if (entry.needs_compute) {
            caption(reg, entry.title, "");
            host.textContent = "";
            const go = h("button.sm-btn.sm-btn-primary", { type: "button", onclick: () => {
                go.disabled = true;
                go.textContent = "Computing…";
                fetchEntry(s, p, true).then((made) => render(s, p, reg, made)).catch((err) => {
                    go.disabled = false;
                    go.textContent = "Compute";
                    // C8: the failure stays beside the button, not in a toast.
                    const said = window.ScimapError.node(err, { where: "step" });
                    said.setAttribute("role", "alert");
                    go.after(said);
                });
            } }, "Compute");
            host.append(h("div.sm-vcompute", null,
                h("p", null, h("b", null, viewOf(s, p.view).name), " needs the pairs scored at several radii, which this step did not compute."),
                h("div.sm-vcompute-row", null, go, h("span", null, (entry.cost || "a few seconds") +
                    " · computed in memory; the step's result is unchanged"))));
            done();
            return;
        }
        if (entry.error) {
            caption(reg, entry.title, "");
            host.textContent = "";
            host.append(h("p.sm-figure-error", null, "SCIMAP Pro could not draw this view: " + entry.error));
            done();
            return;
        }
        if (entry.unavailable) {
            // A view this data cannot say anything with (a gated dot plot whose
            // dots would all be one size, D3): the reason, never a blank frame.
            caption(reg, entry.title, "");
            host.textContent = "";
            host.append(h("p.sm-figure-empty", null, entry.unavailable));
            done();
            return;
        }
        if (entry.image) {
            caption(reg, entry.title, "a picture drawn by SCIMAP Pro");
            host.textContent = "";
            host.append(h("img.sm-view-img", { src: entry.image, alt: entry.title }));
            done();
            return;
        }
        caption(reg, entry.title, entry.note || "", topSwitch(s, p, entry));
        if (entry.notice && reg.notice) {
            reg.notice.append(icon("info", "xs"), h("span", null, entry.notice));
            reg.notice.hidden = false;
        }
        const k = viewKey(s.cell.id, s.run.run_id, p.view, drawOpts(s, p));
        host.textContent = "";
        // A network zooms on the wheel (owner, 2026-12-06); other plots keep the page scrolling past them.
        const config = p.view === "network" ? { config: { scrollZoom: true } } : undefined;
        window.ScimapFigures.mount(host, withNames(s, entry), k, config).then((div) => {
            div.__smPanel = { cellId: s.cell.id, panelId: p.id };
            applyPoints(div, Number(p.opts.points) || 1);
            plotTools(s, p, reg, div);
            if (!div.__smWired && div.on) {
                div.__smWired = true;
                div.on("plotly_click", (ev) => drill(div.__smPanel, ev));
            }
            done();
        }).catch((err) => {
            host.textContent = "";
            host.append(h("p.sm-figure-error", null, err.message));
            done();
        });
    }

    // -- pickers -----------------------------------------------------------

    // The chip that opened a picker, drawn again after the plot changed.
    function chipFor(s, p, key) {
        return () => document.querySelector('[data-sm-opt="' + s.cell.id + "/" + p.id + "/" + key + '"]');
    }

    function onePicker(anchor, s, p, key) {
        const c = control(s, key);
        window.ScimapUi.pickList(anchor, { title: c.label, noun: c.noun || "values", reanchor: chipFor(s, p, key),
            items: c.choices.map((v) => ({ value: v, label: choiceLabel(c, v) })),
            value: effective(s, p, key), onChange: (v) => setOpt(s.cell.id, p.id, key, v === "" ? null : v) });
    }

    // A checklist that applies as it changes: what a view is narrowed to
    // (scimapUi.js: search, All / Selected, drag to select, Undo).
    function multiPicker(anchor, s, p, key) {
        const c = control(s, key);
        window.ScimapUi.pickList(anchor, { title: c.label, noun: c.noun || "values", items: c.choices, multiple: true,
            reanchor: chipFor(s, p, key),
            value: valueOf(s, p, key), onChange: (values, every) => setOpt(s.cell.id, p.id, key, every ? null : values) });
    }

    // -- drill-down --------------------------------------------------------

    function fmt(value) {
        if (typeof value !== "number" || !isFinite(value)) return value === null || value === undefined ? "" : String(value);
        const a = Math.abs(value);
        return a >= 100 ? String(Math.round(value)) : a >= 1 ? value.toFixed(1) : value.toPrecision(2);
    }

    /** A plain "Only ..." for a click on a pair matrix. Cell-cell interaction: rows are the cells looked at, columns
     *  their neighbors; distance: from the row's cells to the column's. */
    function onlyLabel(opt, value, tool) {
        if (tool === "interaction") {
            if (opt === "from") return value + " with every cell type";
            if (opt === "to") return "Every cell type next to " + value;
        }
        if (opt === "from") return "From " + value + " to every cell type";
        if (opt === "to") return "Every cell type to " + value;
        return "Only " + value;
    }

    // An axis category the figure labels with its cell count ("T cell (n=4,052)"): the category alone, for the
    // menu's words and for what a click narrows to (a filter on "T cell (n=4,052)" matched nothing).
    const bareCategory = (v) => (typeof v === "string" ? v.replace(/\s*\(n=[\d,.]+\)\s*$/, "") : v);

    function drill(where, ev) {
        const s = step(where.cellId);
        const p = panelOf(s, where.panelId);
        const pt = ev && ev.points && ev.points[0];
        if (!s || !p || !pt) return;
        const view = viewOf(s, p.view);
        const axes = view.axes || {};
        if (!Object.keys(axes).length) return;
        const horizontal = pt.data && pt.data.orientation === "h";
        const vals = {
            x: bareCategory(horizontal ? pt.y : pt.x),
            y: bareCategory(horizontal ? pt.x : pt.y),
            series: pt.data && pt.data.name,
        };
        const tool = s.cell.tool;
        const value = pt.z !== undefined ? pt.z : (axes.y ? null : vals.y);
        const parts = [];
        if (axes.y && vals.y !== undefined) parts.push(String(vals.y));
        if (axes.x && vals.x !== undefined) parts.push(String(vals.x));
        let head = parts.join(tool === "interaction" ? " next to " : axes.x && axes.x.role === "to" ? " → " : " · ");
        if (axes.series && vals.series) head += " · " + vals.series;
        const items = [];
        if (tool === "interaction" && typeof value === "number" && isFinite(value)) {
            // The matrix's number said in words: the log2 ratio of neighbors to chance.
            const said = Math.abs(value) < 0.05 ? "About as often as chance"
                : (value > 0 ? "More" : "Fewer") + " neighbors than chance";
            items.push({ label: head, heading: true },
                { label: said + " (log2 " + (value > 0 ? "+" : "−") + fmt(Math.abs(value)) + ")", heading: true });
        } else {
            if (value !== null && value !== undefined && value !== "") head += "   " + fmt(value);
            items.push({ label: head, heading: true });
        }
        const fill = (text) => String(text).replace(/\{(\w+)\}/g, (_, a) => (vals[a] === undefined ? "" : String(vals[a])));
        const offered = new Set((s.catalogue.views || []).map((v) => v.id));
        (view.actions || []).forEach((a) => {
            if (a.view && !offered.has(a.view)) return;
            if (Object.values(a.set || {}).some((axis) => axis && vals[axis] === undefined)) return;
            items.push({ label: fill(a.label), icon: a.view ? (viewOf(s, a.view).icon || "grid") : "check", onSelect: () => {
                const opts = Object.assign({}, p.opts);
                Object.entries(a.set || {}).forEach(([opt, axis]) => {
                    const c = control(s, opt);
                    if (!axis) delete opts[opt];
                    else opts[opt] = c && c.type === "multi" ? [String(vals[axis])] : String(vals[axis]);
                });
                update(s.cell.id, p.id, { view: a.view || p.view, opts });
            } });
        });
        // What an action above already narrows (from, by this axis) is not
        // offered again as a plain "Only".
        const covered = new Set();
        (view.actions || []).forEach((a) => Object.entries(a.set || {}).forEach(([opt, axis]) => {
            if (axis && !a.view) covered.add(opt + ":" + axis);
        }));
        const tissue = new Map();
        ["y", "x", "series"].forEach((axis) => {
            const a = axes[axis];
            const v = vals[axis];
            if (!a || v === undefined || v === null) return;
            const c = control(s, a.opt);
            if (a.opt && (view.controls || []).includes(a.opt) && c && c.type === "multi" && c.choices.includes(String(v)) &&
                !covered.has(a.opt + ":" + axis) && !items.some((it) => it.label === onlyLabel(a.opt, v, tool))) {
                items.push({ label: onlyLabel(a.opt, v, tool), icon: "check", onSelect: () => setOpt(s.cell.id, p.id, a.opt, [String(v)]) });
            }
            if (a.column && s.ctx.viewColumn) {
                if (!tissue.has(a.column)) tissue.set(a.column, []);
                if (!tissue.get(a.column).includes(String(v))) tissue.get(a.column).push(String(v));
            }
        });
        // Both kinds of a pair are one look at the tissue, not two.
        tissue.forEach((values, column) => items.push({ label: (values.length > 1 ? "Show both" : "Show " + values[0]) + " in the tissue", icon: "image",
            onSelect: () => s.ctx.viewColumn(column, values) }));
        if (items.filter((it) => !it.heading).length < 1) return;
        const e = ev.event || {};
        if (!drillAnchor || !drillAnchor.isConnected) {
            drillAnchor = h("span.sm-drill-anchor", { "aria-hidden": "true" });
            (document.getElementById("sm_workspace") || document.body).append(drillAnchor);
        }
        drillAnchor.style.left = (e.clientX || 0) + "px";
        drillAnchor.style.top = (e.clientY || 0) + "px";
        s.ctx.closeFloating();
        const plot = ev.event && ev.event.target && ev.event.target.closest && ev.event.target.closest(".sm-plotly");
        if (plot && window.Plotly && window.Plotly.Fx) window.Plotly.Fx.unhover(plot);
        s.ctx.menu(drillAnchor, items);
    }

    // -- download, fullscreen -------------------------------------------------

    function entryFor(s, p) {
        const view = viewOf(s, p.view);
        // The image the page shows, so the download draws the same one (A9b).
        const opts = drawOpts(s, p);
        const hidden = hiddenGroups(s.cell.id, p.id);
        return { name: p.id, view: p.view, opts: hidden.length ? Object.assign({}, opts, { hidden }) : opts,
            title: view.name };
    }

    // The groups hidden on the plot (a legend click): their traces' names, so the download leaves them out too.
    function hiddenGroups(cellId, panelId) {
        const reg = blocks.get(cellId + "/" + panelId);
        const div = reg && reg.block.querySelector(".sm-plotly");
        const names = new Set();
        ((div && div.data) || []).forEach((t) => {
            if ((t.visible === "legendonly" || t.visible === false) && t.name != null && t.name !== "") names.add(String(t.name));
        });
        return Array.from(names);
    }

    function download(anchor, s, p) {
        s.ctx.figureMenu(anchor, s.cell, entryFor(s, p));
    }

    function fullscreen(reg, force) {
        const on = force === undefined ? !reg.full : Boolean(force);
        if (on === Boolean(reg.full)) return;
        const block = reg.block;
        if (on) {
            reg.placeholder = h("div.sm-view-placeholder", { style: { height: block.offsetHeight + "px" } });
            block.before(reg.placeholder);
            reg.full = h("div.sm-view-full", { role: "dialog", "aria-modal": "true", "aria-label": "Fullscreen view" });
            reg.full.append(block);
            (document.getElementById("sm_workspace") || document.body).append(reg.full);
            reg.onKey = (e) => { if (e.key === "Escape" && !document.querySelector(".sm-menu, .sm-vpick")) fullscreen(reg, false); };
            document.addEventListener("keydown", reg.onKey);
        } else {
            reg.placeholder.replaceWith(block);
            reg.full.remove();
            reg.full = null;
            reg.placeholder = null;
            document.removeEventListener("keydown", reg.onKey);
        }
        block.classList.toggle("is-full", on);
        const full = block.querySelector('[aria-label="Fullscreen"], [aria-label="Exit fullscreen (Esc)"]');
        if (full) {
            full.setAttribute("aria-label", on ? "Exit fullscreen (Esc)" : "Fullscreen");
            full.title = full.getAttribute("aria-label");
            full.textContent = "";
            full.append(icon(on ? "unfull" : "full"));
        }
        // plotly keeps the height it was drawn at: give it the room, then back.
        requestAnimationFrame(() => {
            const plot = block.querySelector(".sm-plotly");
            if (!plot || !window.Plotly || !plot.layout) return;
            if (on) {
                plot.__smHeight = plot.layout.height;
                const room = Math.max(plot.__smHeight || 0, reg.host.clientHeight - 12);
                window.Plotly.relayout(plot, { height: room });
            } else if (plot.__smHeight) {
                window.Plotly.relayout(plot, { height: plot.__smHeight });
            } else {
                window.Plotly.Plots.resize(plot);
            }
        });
    }

    // -- the plotted numbers, as CSV -----------------------------------------

    const TYPED = { f8: Float64Array, f4: Float32Array, i4: Int32Array, i2: Int16Array, i1: Int8Array,
        u4: Uint32Array, u2: Uint16Array, u1: Uint8Array };

    function decode(values) {
        if (values && typeof values === "object" && values.bdata) {
            const raw = atob(values.bdata);
            const bytes = new Uint8Array(raw.length);
            for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
            const Typed = TYPED[values.dtype] || Float64Array;
            const flat = Array.from(new Typed(bytes.buffer));
            if (values.shape) {
                const [rows, cols] = String(values.shape).split(",").map(Number);
                if (cols) return Array.from({ length: rows }, (_, r) => flat.slice(r * cols, (r + 1) * cols));
            }
            return flat;
        }
        return values || [];
    }

    // `[header, rows]` from a drawn figure: a heatmap's matrix, bars' heights.
    function plotted(figure) {
        const data = (figure && figure.data) || [];
        const heats = data.filter((t) => t.type === "heatmap" && t.z);
        if (heats.length) {
            // The values as plotted are not always the values: a log distance matrix holds log1p of each
            // distance (its colour bar is ticked in distances), written back as distances here.
            const values = (t) => decode(t.z).map((row) => Array.from(row).map((v) =>
                v === null || !Number.isFinite(v) ? null : (t.meta && t.meta.smLog1p ? Math.expm1(v) : v)));
            const said = (t) => { const title = (t.colorbar || {}).title; return String((title && title.text) || title || "value").replace(/<[^>]+>/g, ""); };
            if (heats.length === 1) {
                const t = heats[0];
                const x = decode(t.x);
                const y = decode(t.y);
                return [[said(t)].concat(x.map(String)), values(t).map((row, i) => [y[i]].concat(row))];
            }
            // Small multiples (one per image): every panel, long form, not the first one alone.
            const rows = [];
            heats.forEach((t, k) => {
                const x = decode(t.x);
                const y = decode(t.y);
                values(t).forEach((row, i) => row.forEach((v, j) => rows.push([t.name || "panel " + (k + 1), y[i], x[j], v])));
            });
            return [["panel", "row", "column", said(heats[0])], rows];
        }
        const bars = data.filter((t) => t.type === "bar");
        if (bars.length) {
            const rows = [];
            bars.forEach((t) => {
                const x = decode(t.x);
                const y = decode(t.y);
                const horizontal = t.orientation === "h";
                const cats = horizontal ? y : x;
                const vals = horizontal ? x : y;
                cats.forEach((c, i) => rows.push([t.name || "", c, vals[i]]));
            });
            return [["series", "category", "value"], rows];
        }
        return null;
    }

    async function csv(cellId, panelId) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!s || !p) return false;
        const view = viewOf(s, p.view);
        if (view.kind === "table" || view.kind === "embedding" || view.kind === "related") return false;
        if (view.kind === "markers") {
            if (!s.hooks.markersCsv) return false;
            const [head, rows] = s.hooks.markersCsv(markerOpts(view, p));
            window.ScimapPlots.csv(((s.run.effective || {}).label || s.cell.tool) + "_" + p.view + ".csv", head, rows);
            return true;
        }
        const entry = await fetchEntry(s, p);
        if (view.kind === "rows") {
            if (!entry || !entry.table) return false;
            const stem = ((s.run.effective || {}).label || s.cell.tool) + "_" + p.view;
            window.ScimapPlots.csv(stem + ".csv", entry.table.columns.map((c) => c.label), entry.table.rows);
            return true;
        }
        const table = entry && entry.figure ? plotted(entry.figure) : null;
        if (!table) return false;
        const stem = ((s.run.effective || {}).label || s.cell.tool) + "_" + p.view;
        window.ScimapPlots.csv(stem + ".csv", table[0], table[1]);
        return true;
    }

    async function call(cellId, panelId) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!s || !p) return "";
        const entry = await fetchEntry(s, p);
        return (entry && entry.call) || "";
    }

    // -- for the sidebar and the keys -----------------------------------------

    function watch(fn) {
        watchers.add(fn);
        return () => watchers.delete(fn);
    }

    function current() {
        if (!selected) return null;
        const s = step(selected.cellId);
        const p = panelOf(s, selected.panelId);
        if (!s || !p) return null;
        return { s, p, view: viewOf(s, p.view), reg: blocks.get(selected.cellId + "/" + selected.panelId) };
    }

    // The 1-4 keys: the selected plot's views, in the bar's order.
    function nth(index) {
        const cur = current();
        if (!cur) return false;
        const v = (cur.s.catalogue.views || [])[index];
        if (!v) return false;
        setView(cur.s.cell.id, cur.p.id, v.id);
        return true;
    }

    // A step that re-ran or left drops what was drawn for it.
    function forget(cellId) {
        steps.delete(cellId);
        for (const k of Array.from(drawn.keys())) if (k.indexOf(cellId + ":") === 0) drawn.delete(k);
        for (const k of Array.from(blocks.keys())) if (k.indexOf(cellId + "/") === 0) blocks.delete(k);
        if (selected && selected.cellId === cellId) selected = null;
        notify();
    }

    /** The scatter drawn in a panel (the inspector's Color by and Annotate). */
    function scatterOf(cellId, panelId) {
        const s = step(cellId);
        return (s && s.embeds && s.embeds[panelId]) || null;
    }

    // WP19: the drawn entry of a panel as the page shows it now (its "In your
    // result" sentences ride on it), and its key, to know when it changed.
    function entryOf(s, p) { return fetchEntry(s, p); }

    function drawnKey(s, p) { return viewKey(s.cell.id, s.run.run_id, p.view, drawOpts(s, p)); }

    /** Highlight what a sentence names on a panel's plot; `target` null clears it. */
    function focus(cellId, panelId, target) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!s || !p) return;
        const embed = scatterOf(cellId, panelId)
            || (p.view === "embedding" && s.hooks && s.hooks.instance ? s.hooks.instance() : null);
        if (embed && embed.spotlight) {
            const names = target ? [].concat(target.pair || [], target.group || [], target.image || []) : [];
            embed.spotlight(names.length ? names.map(String) : null);
            return;
        }
        const reg = blocks.get(cellId + "/" + panelId);
        const div = reg && reg.block.querySelector(".sm-plotly");
        if (div && window.ScimapFigures && window.ScimapFigures.focus) window.ScimapFigures.focus(div, target);
    }

    function firstPanel(cellId) {
        const s = step(cellId);
        return s && s.panels[0] ? s.panels[0].id : null;
    }

    return {
        grid, step, viewOf, control, effective, valueOf, choiceLabel, multiText, setView, show, setOpt, keep, reset, add, remove,
        select, setPicking, watch, current, nth, forget, firstPanel, csv, call, download, multiPicker, onePicker,
        selected: () => selected, WIDE, scatterOf, entryOf, drawnKey, focus, entryFor,
    };
})();
