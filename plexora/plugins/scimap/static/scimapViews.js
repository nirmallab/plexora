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
        "related", "nearby"]);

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
    // A colour range set on an Image overlay (`range`, a distance's; `heat_range`, a density's) too.
    const LOCAL = new Set(["points", "cmap", "mask", "show", "range", "heat_range", "imagemode"]);
    // Related clusters' cut and the person's changes to it: the page redraws them itself (scimapRelated.js).
    ["cut", "apart", "joined", "group_names", "prior"].forEach((k) => LOCAL.add(k));
    // Cell polarization's sliders: uniforms on the page's arrows (scimapEmbed.js `setPolarOpt`), no redraw.
    ["polar_scale", "polar_opacity", "polar_min"].forEach((k) => LOCAL.add(k));

    // Settings whose empty choice ("Nothing") is a choice: their view starts on a group.
    const NOTHING = new Set(["image_group", "split"]);

    function stable(opts) {
        const out = {};
        Object.keys(opts || {}).sort().forEach((k) => {
            if (LOCAL.has(k)) return;
            const v = opts[k];
            if (v === null || v === undefined || (v === "" && !NOTHING.has(k)) || (Array.isArray(v) && !v.length)) return;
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
            const panels = ((figs && figs.figures) || []).map((f) => ({ id: f.name, view: f.view, opts: Object.assign({}, f.opts || {}),
                back: f.back || null }));
            s = { runId: run.run_id, panels, kept: JSON.stringify(cell.views || null) };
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
        // The step the sidebar shows has its plots now: they are listed there at once, not at the next scroll.
        const follow = ctx && ctx.ws && ctx.ws.follow;
        if (follow && s.panels.length && !(selected && selected.cellId === cell.id)) setTimeout(() => follow.catchUp(), 0);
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
        if (value !== undefined && value !== null && (value !== "" || NOTHING.has(key))) return value;
        const view = viewOf(s, p.view);
        if (view.defaults && view.defaults[key] !== undefined) return view.defaults[key];
        if (!c) return null;
        if (c.type === "segment") return c.choices[0] && c.choices[0].value;
        if (c.type === "toggle") return false;
        if (c.type === "range") return c.min;
        if (!c.choices) return null;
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
        if (!value || !value.length || value.length === all) return all === 1 ? "All" : "All " + all;
        if (value.length <= 2) return value.join(", ");
        return value.length + " of " + all;
    }

    // -- changes -----------------------------------------------------------

    function save(s) {
        clearTimeout(saving.get(s.cell.id));
        saving.set(s.cell.id, setTimeout(() => {
            saving.delete(s.cell.id);
            s.sending = (s.sending || 0) + 1;
            Promise.resolve(s.ctx.op({ op: "set_views", id: s.cell.id, views: s.panels.map((p) => Object.assign({ id: p.id, view: p.view, opts: p.opts }, p.back ? { back: p.back } : {})) }, { quiet: true }))
                .then((answer) => {
                    const held = answer && ((answer.view && answer.view.notebook.cells) || []).find((c) => c.id === s.cell.id);
                    if (held) s.kept = JSON.stringify(held.views || null);
                }).catch(() => { /* the page says a save failed */ }).finally(() => { s.sending -= 1; });
        }, 450));
    }

    /** The step's plots as the notebook holds them now: the assistant or another window set them, and the page takes
     *  them on. What the person is changing here meanwhile stays. */
    function adopt(cell) {
        const s = steps.get(cell.id);
        if (!s || saving.has(cell.id) || s.sending) return;
        const held = JSON.stringify(cell.views || null);
        if (held === s.kept) return;
        s.kept = held;
        if (!cell.views || !cell.views.length) return;
        const said = (list) => JSON.stringify(list.map((p) => [p.id, p.view, Object.keys(p.opts || {}).sort().map((k) => [k, p.opts[k]])]));
        if (said(cell.views) === said(s.panels)) return;
        s.panels = cell.views.map((p) => ({ id: p.id, view: p.view, opts: Object.assign({}, p.opts || {}), back: p.back || null }));
        if (selected && selected.cellId === cell.id && !panelOf(s, selected.panelId)) selected = null;
        paintGrid(cell.id);
        notify();
    }

    function update(cellId, panelId, patch) {
        const s = step(cellId);
        const p = panelOf(s, panelId);
        if (!p) return;
        const wasView = p.view;
        if (patch.view) p.view = patch.view;
        if (patch.opts) p.opts = patch.opts;
        // The heatmap a pair map was opened from: kept while the pair map is shown, forgotten once the panel
        // shows another view by any other way.
        if ("back" in patch) p.back = patch.back || null;
        else if (p.back && wasView !== p.view) p.back = null;
        save(s);
        const kind = (v) => viewOf(s, v).kind;
        if (wasView !== p.view && (kind(wasView) === "embedding" || kind(p.view) === "embedding" ||
            WIDE.has(wasView) !== WIDE.has(p.view))) paintGrid(cellId);
        else repaint(cellId, panelId);
        notify();
    }

    /** The person picks another view of a result (its switcher, the 1-4 keys). */
    function setView(cellId, panelId, viewId) {
        window.PlexoraTelemetry?.use("notebook.result.view");
        // Already drawn beside it: that plot is picked, never drawn twice.
        const s = step(cellId), other = s && s.panels.find((x) => x.id !== panelId && x.view === viewId);
        if (other) { select(cellId, other.id); return; }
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
            const embed = ["mask", "show", "range", "heat_range"].includes(key) && s.embeds && s.embeds[panelId];
            if (embed && embed.setOverlayOpt) embed.setOverlayOpt(key, value === undefined ? null : value, true);
            // A polarization slider already moved the arrows as it was dragged: kept now, nothing redrawn.
            notify();
            return;
        }
        // Another pair: a colour range set for the last one says nothing about this one.
        if (key === "pair_from" || key === "pair_to") {
            delete opts.range;
            delete opts.heat_range;
        }
        update(cellId, panelId, { opts });
    }

    /** Several settings at once, then the view drawn again once (Related clusters' Show and Markers: Show
     *  starts from its default set, so a hand-picked list goes with it). An empty value is removed. */
    function setOpts(cellId, panelId, patch) {
        const p = panelOf(step(cellId), panelId);
        if (!p) return;
        const opts = Object.assign({}, p.opts);
        Object.entries(patch || {}).forEach(([k, v]) => {
            if (v === null || v === undefined || (Array.isArray(v) && !v.length)) delete opts[k];
            else opts[k] = v;
        });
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
        if (!s.levels && typeof ResizeObserver === "function") {
            s.levels = new ResizeObserver(() => { clearTimeout(s.leveling); s.leveling = setTimeout(() => level(s), 160); });
        }
        if (s.levels) { s.levels.disconnect(); s.levels.observe(s.grid); }
    }

    // Two plots side by side are one height: the shorter one is drawn taller instead of leaving its card empty
    // below it. Stacked, each is as tall as it needs.
    function level(s) {
        if (!s.grid || !s.grid.isConnected || !window.Plotly || !window.ScimapFigures.grows) return;
        const plots = Array.from(s.grid.children).map((block) => {
            const div = block.querySelector(".sm-figure-plot .sm-plotly");
            return div && div._fullLayout ? { block, div, host: block.querySelector(".sm-figure-plot") } : null;
        }).filter(Boolean);
        const beside = s.grid.classList.contains("is-pair") && plots.length === 2 && s.grid.children.length === 2
            && !s.grid.closest(".sm-view-full") && Math.abs(plots[0].block.offsetTop - plots[1].block.offsetTop) < 2;
        plots.forEach((p) => {
            if (p.div.__smOwn === undefined || !window.ScimapFigures.grows(p.div)) p.div.__smOwn = p.div._fullLayout.height;
            p.over = p.host.offsetTop - p.block.offsetTop;
        });
        const tall = Math.max(0, ...plots.map((p) => p.over + p.div.__smOwn));
        plots.forEach((p) => {
            if (!window.ScimapFigures.grows(p.div)) return;
            const height = beside ? tall - p.over : p.div.__smOwn;
            if (Math.abs(height - p.div._fullLayout.height) > 3) window.Plotly.relayout(p.div, { height });
        });
    }

    // Two maps of the same cells: Batch correction's Before and After, each titled, or a UMAP in two colors. Side by
    // side, anything else (the measures) a full row under them.
    function twin(s) {
        return (s.panels.some((p) => p.view === "before") && s.panels.some((p) => p.view === "after"))
            || s.panels.filter((p) => p.view === "embedding").length === 2;
    }

    function panelBlock(s, p) {
        const block = h("figure.sm-figure.sm-view", { "data-panel": p.id });
        // One line over the plot: its title (the view is chosen in the
        // sidebar's cards, so the bar does not repeat it), what it is
        // narrowed to, and three quiet tools.
        const caption = h("figcaption.sm-view-title");
        const chipsHost = h("div.sm-view-chips");
        const toolsHost = h("span.sm-view-tools");
        const bar = h("div.sm-view-bar", null, caption, toolsHost);
        // Under the title, what the plot is of (its cell types, its marker, its image), then its switches.
        const pickHost = h("span.sm-view-pick");
        const ask = h("div.sm-view-ask", null, pickHost, chipsHost);
        const host = h("div.sm-figure-plot");
        // What the drawn view cannot show, said over it (Significant only with no pair below the cut).
        const notice = h("p.sm-view-notice", { hidden: true, role: "status" });
        block.append(bar, ask, notice, host);
        block.addEventListener("pointerdown", () => select(s.cell.id, p.id));
        const reg = { block, bar, caption, notice, chipsHost, toolsHost, pickHost, ask, host, token: 0 };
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
        const paired = twin(s) && (p.view === "before" || p.view === "after" || p.view === "embedding");
        reg.block.classList.toggle("is-wide", !paired && (one || WIDE.has(p.view) || twin(s)));
        reg.block.classList.toggle("is-twin", paired);
        reg.block.classList.toggle("is-embedding", view.kind === "embedding");
        paintBar(s, p, reg);
        paintPlot(s, p, reg);
    }

    // What a view is narrowed to, one chip each that opens its list or clears
    // it. A view showing everything has no chips: its controls are in the
    // sidebar. What the plot is of has its own place (`subjects`).
    function chips(s, p) {
        const view = viewOf(s, p.view);
        const out = [];
        (view.controls || []).filter((k) => !(view.subjects || []).includes(k)).forEach((k) => {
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
        reg.bar.hidden = reg.ask.hidden = view.kind === "embedding";
        if (view.kind === "embedding") return;
        reg.pickHost.replaceChildren(...subjects(s, p));
        reg.pickHost.hidden = !reg.pickHost.childNodes.length;
        reg.chipsHost.append(...chips(s, p), ...quickSegments(s, p));
        reg.chipsHost.hidden = !reg.chipsHost.childNodes.length;
        reg.ask.hidden = reg.pickHost.hidden && reg.chipsHost.hidden;
        reg.toolsHost.append(...tools(s, p, reg));
    }

    // How a choice is read after the one before it: "CD8 T cell → Tumor", "PD1 in Macrophage".
    const JOINS = { pair_to: "→", to: "→", polar_toward: "→", polar_group: "·", markerB: "against", within: "in", region: "in" };
    const IMAGE_KEYS = new Set(["image", "images", "polar_image"]);
    // A map that shows one of two things: the switch between them stands on its bar, and the marker or the cells only
    // the second one reads show with it.
    const MODES = { tint: "marker", gene_color: "gene", edge_color: null };
    const READ_BY = { feature: "tint", within: "tint", markerA: "gene_color" };

    /** What the plot is of, chosen on it (owner, 2026-12-28): its cell types, marker or group in one control that reads
     *  as a phrase, then its image or images. Every key of the view's `subjects` (views.py `plot_keys`); one with
     *  nothing to choose between is left out. `chosen`, once the plot is drawn: what it shows where a choice was not
     *  there to draw (Cell polarization: a pair the step never tested), and what there is to choose. */
    function subjects(s, p, chosen) {
        const view = viewOf(s, p.view), colors = s.catalogue.colors || {};
        const read = (k) => !(view.controls || []).includes(READ_BY[k]) || effective(s, p, READ_BY[k]) === MODES[READ_BY[k]];
        const keys = (view.subjects || []).filter((k) => ((control(s, k) || {}).choices || []).length > 1 && read(k));
        const side = (key, c, name, said, open, mark) => h("button.sm-emb-pairchip-side", { type: "button", "aria-haspopup": "dialog",
            "data-sm-opt": s.cell.id + "/" + p.id + "/" + key + (mark || ""), "aria-label": c.label + ": " + said + ". Change",
            "data-tooltip": c.label + (c.note ? ": " + c.note : ""), onclick: (e) => open(e.currentTarget) },
        colors[name] ? h("span.sm-emb-pairchip-dot", { style: { background: colors[name] } }) : null,
        h("span.sm-emb-pairchip-name", null, said), icon("chevD", "xs"));
        const out = [];
        let chip = null;
        keys.filter((k) => !IMAGE_KEYS.has(k)).forEach((k) => {
            const c = control(s, k);
            if (!chip || !JOINS[k]) { chip = h("span.sm-emb-pairchip.sm-view-of"); out.push(chip); }
            else chip.append(h("span.sm-emb-pairchip-arrow", { "aria-hidden": "true" }, JOINS[k]));
            if (c.type === "pair") {
                const [a, b] = pairSides(s, p, k);
                const one = (which, name) => side(k, { label: "Cell type " + which.toUpperCase() }, name, name,
                    (anchor) => sidePicker(anchor, s, p, k, which, chipFor(s, p, k + "." + which)), "." + which);
                chip.append(one("a", a), h("span.sm-emb-pairchip-arrow", { "aria-hidden": "true" }, "and"), one("b", b));
            } else if (c.type === "multi") {
                const v = valueOf(s, p, k), some = Array.isArray(v) && v.length && v.length < c.choices.length;
                chip.append(side(k, c, some && v.length === 1 ? v[0] : null, some ? (v.length > 2 ? v.length + " " : v.join(", "))
                    + (v.length > 2 ? manyOf(k, c) : "") : (view.unset || {})[k] || (k === "from" || k === "to" ? "Every cell type"
                    : c.choices.length === 1 ? "All" : "All " + c.choices.length + " " + manyOf(k, c)), (anchor) => multiPicker(anchor, s, p, k)));
            } else {
                const own = (chosen || {})[k], v = own ? own.value : effective(s, p, k);
                chip.append(side(k, c, v, choiceLabel(c, v), (anchor) => onePicker(anchor, s, p, k, null, own && own.only, own && own.value)));
            }
        });
        keys.filter((k) => IMAGE_KEYS.has(k)).forEach((k) => {
            const c = control(s, k), pick = window.ScimapImagePick;
            if (k === "image" && pick) { const made = pick.control({ choices: c.choices }); if (made) out.push(made); return; }
            const called = (v) => (pick ? pick.display(v) : String(v));
            const v = c.type === "multi" ? valueOf(s, p, k) || [] : [effective(s, p, k)];
            const n = c.choices.length, some = v.length && v.length < n;
            const said = !some ? "All " + n + " images" : v.length === 1 ? called(v[0]) : v.length + " of " + n + " images";
            out.push(h("button.sm-ipick", { type: "button", "aria-haspopup": "dialog", "data-sm-opt": s.cell.id + "/" + p.id + "/" + k,
                "aria-label": "Images: " + said + ". Change", "data-tooltip": c.type === "multi" ? "The images this plot reads" : "The image shown",
                onclick: (e) => (c.type === "multi" ? multiPicker : onePicker)(e.currentTarget, s, p, k) },
            icon("image", "xs"), h("span.sm-ipick-name", null, said), h("span.sm-ipick-chev", { "aria-hidden": "true" }, icon("chevD", "xs"))));
        });
        return out;
    }

    const manyOf = (key, c) => (key === "from" || key === "to" ? "cell types" : c.noun || "values");

    // A view's quick two-way switch (a distance's Linear / Log) on the plot's own bar, and only there. Only segment
    // controls and the bins show here: what the plot is of stands before them, the rest in the sidebar.
    function quickSegments(s, p, keep) {
        const view = viewOf(s, p.view);
        return (view.quick || []).filter((k) => !keep || keep(k)).map((k) => {
            const c = control(s, k);
            if (c && c.type === "bins" && window.ScimapBins && (view.controls || []).includes(k)) return binsButton(s, p, k, c);
            if (!c || c.type !== "segment" || !(view.controls || []).includes(k) || !window.ScimapUi) return null;
            const seg = window.ScimapUi.segmented({ label: c.label, className: "sm-view-quick",
                choices: c.choices.map((x) => ({ value: x.value, label: x.label })),
                value: effective(s, p, k), onChange: (v) => setOpt(s.cell.id, p.id, k, v) });
            // What the switch is: its name and what each choice means (the sidebar's words), on hover.
            seg.node.setAttribute("data-tooltip", c.label + (c.note ? ": " + c.note : ""));
            return seg.node;
        }).filter(Boolean);
    }

    // The bins of a plot by distance, on its own bar: what they are, and the card that sets them (scimapBins.js).
    function binsButton(s, p, key, c) {
        const get = (k) => effective(s, p, k);
        return h("button.sm-view-bins", { type: "button", "aria-haspopup": "dialog", "data-sm-opt": s.cell.id + "/" + p.id + "/" + key,
            "aria-label": "Bins: " + window.ScimapBins.text(c, get), "data-tooltip": "Set the bins", onclick: (e) => window.ScimapBins.open(e.currentTarget, { control: c, get,
                set: (patch) => setOpts(s.cell.id, p.id, patch), reanchor: chipFor(s, p, key) }) },
        window.ScimapBins.text(c, get), icon("chevD", "xs"));
    }

    /** The numbers under a plot, with their download. */
    function tableUnder(s, p, table) {
        return h("div.sm-view-table", null,
            h("div.sm-view-table-bar", null, h("button.sm-btn", { type: "button", "data-tooltip": "Every row, as CSV",
                onclick: () => csv(s.cell.id, p.id) }, icon("download", "xs"), h("span", null, "Download table"))),
            rowsTable(table));
    }

    function tools(s, p, reg) {
        const view = viewOf(s, p.view);
        const out = [customizeButton(s, p), quiet(iconButton("full", "Fullscreen", () => fullscreen(reg)), "Fullscreen")];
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

    /** A `{columns, rows}` table, numbers right-aligned, an empty cell as a dash. A `hidden` column is in the
     *  CSV alone. */
    function rowsTable(table) {
        const fmt = (v, c) => said(v, c).replace(/^-(0(\.0+)?)$/, "$1");   // a rounded -0.004 is 0
        // Two digits that count, and more where two would say 0.05 of a number that is not: 0.0504 beside "none passes".
        const near = (v) => {
            for (let d = 2; d <= 5; d += 1) {
                const t = v.toLocaleString(undefined, { maximumSignificantDigits: d });
                if (d === 5 || v === 0.05 || Math.abs(v - 0.05) >= 0.0005 || Number(v.toPrecision(d)) !== 0.05) return t;
            }
            return String(v);
        };
        const said = (v, c) => v === null || v === undefined ? "—" : typeof v === "number"
            ? v && Math.abs(v) < 1 && !(c && c.digits) ? near(v)   // 0.04 mm² is not 0
            : v.toLocaleString(undefined, { maximumFractionDigits: 1, ...(c && c.digits ? { minimumFractionDigits: c.digits, maximumFractionDigits: c.digits } : {}) })
            : String(v);
        const shown = (row) => row.filter((_, i) => !(table.columns[i] && table.columns[i].hidden));
        const columns = shown(table.columns);
        const head = h("tr", null, columns.map((c) => h("th" + (c.num ? ".is-num" : ""), null, c.label)));
        const body = h("tbody", null, table.rows.map((r) => h("tr", null,
            shown(r).map((v, i) => h("td" + (columns[i] && columns[i].num ? ".is-num" : ""), null, fmt(v, columns[i]))))));
        return h("div.sm-plain-scroll", null, h("table.sm-table", null, h("thead", null, head), body));
    }

    function caption(reg, title, note, extra) {
        reg.caption.textContent = "";
        if (reg.notice) { reg.notice.hidden = true; reg.notice.textContent = ""; }
        if (!title) return;
        // What it is made from (the unit, how images were pooled) is on hover: no second line under the title.
        reg.caption.append(h("b", { "data-tooltip": [title.length > 60 ? title : "", note].filter(Boolean).join(". ") || null }, title));
        if (extra) reg.caption.append(extra);
    }

    /** The step a plot leads to, on its own numbers (Within distance: Compare groups on the pair shown). */
    function offerButton(s, entry) {
        const o = entry.offer;
        return o && s.ctx.addTool ? h("button.sm-btn-link.sm-view-all", { type: "button",
            onclick: () => s.ctx.addTool(o.tool, o.params || {}, s.cell.id, { offer: true }) }, o.label) : null;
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

    /** A bar of Top markers pressed: that marker on the tissue, the way back kept. Null where the step has no map. */
    function markerToTissue(s, p) {
        const id = inPlace(s, "tissue");
        const map = viewOf(s, id);
        if (!map || map.id !== id || !control(s, "gene_color")) return null;
        return (marker) => update(s.cell.id, p.id, { view: id, back: { view: p.view, opts: Object.assign({}, p.opts) },
            opts: Object.assign({}, p.opts, { markerA: marker, gene_color: "gene", mask: "filled" }) });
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
            host.append(h("div.sm-view-table", null, s.hooks.table ? s.hooks.table() : h("p.sm-figure-error", null, (s.cell || {}).tool === "custom_plot" ? "No table yet. End the code with numbers = your table and it shows here." : "No table for this step.")));
            return;
        }
        if (view.kind === "markers") {
            // Find markers' Top markers (scimapMarkers.js): drawn here from the step's summary, so a change of
            // display or setting is applied at once and nothing is asked of the server.
            host.style.minHeight = "";
            caption(reg, view.name, "");
            const node = s.hooks.markers && window.ScimapMarkers
                ? s.hooks.markers(markerOpts(view, p), s.cell.id + "/" + p.id, markerToTissue(s, p)) : null;
            host.textContent = "";
            host.append(node || h("p.sm-figure-error", null, "No ranking for this step."));
            return;
        }
        if (view.kind === "related") {
            // Related clusters (scimapRelated.js): the server sends the cluster means and the tree; the cut, the
            // groups and the merges are drawn and kept here.
            if (!host.firstChild) host.append(h("p.sm-figure-wait", null, "Reading…"));
            waiting(host, fetchEntry(s, p)).then((entry) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.style.minHeight = "";
                if (!entry || entry.error || !entry.related || !s.hooks.related) {
                    host.append(h("p.sm-figure-error", null, (entry && entry.error) || (view.name || "This view") + " cannot be drawn for this step."));
                    return;
                }
                // The default markers are known once read: the sidebar's Markers shows them as the default.
                view.defaults = Object.assign({}, view.defaults || {}, { [entry.related.control || "related_markers"]: entry.related.default });
                caption(reg, entry.title || view.name, entry.related.reads
                    ? (entry.related.compare === "kinds" ? entry.related.reads.charAt(0).toUpperCase() + entry.related.reads.slice(1)
                        : "Means of " + entry.related.reads) : "");
                // `set`: the plot's own Markers and Show (on_plot, owner 2026-12-22) change what the server sends.
                host.append(s.hooks.related({ payload: entry.related, opts: p.opts,
                    keep: (patch) => keep(s.cell.id, p.id, patch),
                    set: (patch) => setOpts(s.cell.id, p.id, patch) }));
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
            waiting(host, fetchEntry(s, p)).then((entry) => {
                if (token !== reg.token) return;
                host.textContent = "";
                host.style.minHeight = "";
                if (!entry || entry.error || !entry.table) {
                    host.append(h("p.sm-figure-error", null, (entry && entry.error) || "No table for this view."));
                    return;
                }
                caption(reg, entry.title, "");
                host.append(tableUnder(s, p, entry.table));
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
                    // A second UMAP beside the first keeps its own color; the first one's is the step's.
                    panel: p.id, color: p.opts.color || null, onColor: (column) => setOpt(s.cell.id, p.id, "color", column),
                    onCmap: (name) => setOpt(s.cell.id, p.id, "cmap", name) });
                return;
            }
            // Every other scatter (tissue maps, PCA) is the same WebGL scatter
            // over every cell, from the view spec the download draws (C5, A9b).
            waiting(host, fetchEntry(s, p)).then((entry) => {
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
        waiting(host, fetchEntry(s, p)).then((entry) => {
            if (token !== reg.token) return;
            render(s, p, reg, entry);
        }).catch((err) => {
            if (token !== reg.token) return;
            host.textContent = "";
            host.style.minHeight = "";
            host.append(h("p.sm-figure-error", null, err.message));
        });
    }

    /** The plot on show gives way while the one asked for is drawn: the last view stood there under the new one's
     *  title and controls, and read as it. */
    function waiting(host, made) {
        const late = setTimeout(() => { host.smWaits = (host.smWaits || 0) + 1; host.classList.add("is-waiting"); }, 250);
        const off = () => {
            clearTimeout(late);
            if (!host.smWaits) return;
            host.smWaits -= 1;
            if (!host.smWaits) host.classList.remove("is-waiting");
        };
        made.then(off, off);
        return made;
    }

    // One scatter per panel, kept across repaints; a new spec (another image,
    // colour or point size) is handed to the one already drawn.
    function mountScatter(s, p, reg, entry) {
        const host = reg.host;
        Array.from(host.childNodes).forEach((n) => { if (!(n.classList && n.classList.contains("sm-emb"))) n.remove(); });
        const view = viewOf(s, p.view);
        const owns = (k) => (view.controls || []).includes(k);
        // The colour map is the page's setting (LOCAL): a drawn spec kept from
        // before it changed must not put the old one back. With none chosen, the
        // view's own default stands (a distance's near-to-far map, 2026-12-16).
        const scatter = Object.assign({}, entry.scatter, { cmap: p.opts.cmap || entry.scatter.cmap || null });
        // An Image overlay's mask and layers are kept on the page (LOCAL): a spec drawn before they changed keeps
        // the ones chosen since.
        if (scatter.overlay) {
            scatter.overlay = Object.assign({}, scatter.overlay);
            if (p.opts.mask) scatter.overlay.mask = p.opts.mask;
            if (p.opts.show) scatter.overlay.show = p.opts.show;
            if (p.opts.range) scatter.overlay.range = p.opts.range;
            if (p.opts.heat_range) scatter.overlay.heat_range = p.opts.heat_range;
        }
        // Cell polarization's sliders are kept on the page (LOCAL): a spec drawn before they moved keeps them.
        if (scatter.polar) {
            scatter.polar = Object.assign({}, scatter.polar);
            [["polar_scale", "scale"], ["polar_opacity", "opacity"], ["polar_min", "min"]].forEach(([k, name]) => {
                if (typeof p.opts[k] === "number") scatter.polar[name] = p.opts[k];
            });
        }
        // Every Image overlay has Tissue map | Image overlay on its plot bar (owner, 2026-12-16; pairs and Cell
        // polarization's vectors first): with the image off (`imagemode`, kept on the page) the cells show alone,
        // the overlay kept for when the image comes back (scimapEmbed.js `imageMode`). A Tissue map whose step
        // also has the Image overlay shows the same switch, which moves the panel to it.
        const pair = Boolean(scatter.overlay || scatter.overlay_off);
        const overlayToo = !pair && p.view === "tissue" && (s.catalogue.views || []).some((v) => v.id === "overlay");
        if (pair && p.opts.imagemode === "map" && scatter.overlay) {
            scatter.overlay_off = scatter.overlay;
            scatter.overlay = null;
        }
        // The switch is built with the map: a map without it is not reused for one that has it.
        const embed = window.ScimapEmbed.mount(host, s.cell.id + ":" + s.run.run_id + ":" + p.id + (pair || overlayToo ? ":img" : ""), {
            notebookId: s.ctx.nb.id, cell: s.cell.id, theme: "light", scatter,
            // Cell polarization: a cell's direction, strength and angle to its target on hover.
            inspect: Boolean(scatter.polar),
            // Which of the pair this is, a tag the eye finds first: Before grey, After tinted.
            leading: p.back ? backButton(s, p)
                : twin(s) && (p.view === "before" || p.view === "after")
                ? h("span.sm-emb-twin.is-" + p.view, null, p.view === "before" ? "Before correction" : "After correction") : null,
            // Cell polarization's map: no Customize on its bar (owner 2026-12-16); the sidebar opens on the plot.
            trailing: scatter.polar ? [] : [customizeButton(s, p)], legendExtras: quickSegments(s, p, (k) => !(k in MODES)),
            // Cell types: Edit gates beside Tissue map | Image overlay (owner, 2026-12-16), on the image shown.
            beside: s.cell.tool === "celltypes" && (pair || overlayToo) && window.ScimapCells && window.ScimapCells.editGatesButton
                ? [window.ScimapCells.editGatesButton(s.cell, s.ctx, { bar: true })] : null,
            // What the map is of (a hotspot's cell type, a gradient's marker); its image is in its own list.
            subjects: [...quickSegments(s, p, (k) => k in MODES), ...subjects(s, p).filter((n) => n.classList.contains("sm-view-of"))],
            onAnnotate: () => s.ctx.inspect(s.cell.id, p.id, "annotate"),
            // A colour, point size or colour map chosen on the plot is the
            // view's: the download draws it too.
            onColor: (column) => { if (owns("color")) setOpt(s.cell.id, p.id, "color", column); },
            onPoints: (value) => { if (owns("points")) setOpt(s.cell.id, p.id, "points", value); },
            onCmap: (name) => setOpt(s.cell.id, p.id, "cmap", name),
            // A pair map: From and To each open their list on the plot bar; Links and Density switch there too;
            // Tissue map | Image overlay moves between the step's two pair views, the way back kept.
            onPairPick: (side, anchor) => {
                // Cell polarization's sides are the cell type read and what it points toward.
                const key = scatter.polar ? (side === "from" ? "polar_group" : "polar_toward")
                    : side === "from" ? "pair_from" : "pair_to";
                if (!control(s, key)) return;
                // Only what the step tested for the marker shown (owner 2026-12-16): a pair with no row scores nothing.
                const e0 = s.embeds && s.embeds[p.id];
                const q = (e0 && e0.polarSpec && e0.polarSpec()) || scatter.polar;
                const only = !q ? null : side === "from" ? (q.groups_ok ? ["all"].concat(q.groups_ok) : null) : q.towards_ok;
                onePicker(anchor, s, p, key, () => {
                    const e = s.embeds && s.embeds[p.id];
                    return e && e.root ? e.root.querySelector('[data-pair-side="' + side + '"]') : null;
                }, only && only.length ? only : null);
            },
            // Where two types meet: A and B each open their list; where one gathers, the type and side of the edge.
            onPlacesPick: (anchor, side) => {
                const again = () => {
                    const e = s.embeds && s.embeds[p.id];
                    return e && e.root ? e.root.querySelector('[data-pair-side="' + side + '"]') : null;
                };
                if (side === "one") onePicker(anchor, s, p, "area_pair", again);
                else sidePicker(anchor, s, p, "area_pair", side, again);
            },
            onPairOpt: (key, value) => { if (owns(key)) setOpt(s.cell.id, p.id, key, value); },
            // Cell polarization: the marker opens its list on the plot bar.
            onPolarPick: (anchor) => {
                if (!control(s, "polar_marker")) return;
                onePicker(anchor, s, p, "polar_marker", () => {
                    const e = s.embeds && s.embeds[p.id];
                    return e && e.root ? e.root.querySelector("[data-polar-marker]") : null;
                });
            },
            imageToggle: pair || overlayToo,
            onImageMode: pair ? (v) => setOpt(s.cell.id, p.id, "imagemode", v === "map" ? "map" : null) : null,
            onImageSwitch: overlayToo ? (v) => {
                if (v !== "overlay") return;
                const opts = Object.assign({}, p.opts);
                delete opts.imagemode;
                update(s.cell.id, p.id, { view: "overlay", opts });
            } : null,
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
        if (entry.chosen && Object.keys(entry.chosen).length) reg.pickHost.replaceChildren(...subjects(s, p, entry.chosen));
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
            caption(reg, entry.title, entry.fn ? "a picture drawn by SCIMAP Pro" : "drawn by this step's code");
            host.textContent = "";
            host.append(h("img.sm-view-img", { src: entry.image, alt: entry.title }));
            done();
            return;
        }
        caption(reg, entry.title, entry.note || "", topSwitch(s, p, entry) || offerButton(s, entry));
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
            if (entry.table && host.contains(div)) {
                // A plot with its numbers under it (Spatial distance's Within distance).
                host.querySelectorAll(":scope > .sm-view-table").forEach((el) => el.remove());
                host.append(tableUnder(s, p, entry.table));
            }
            applyPoints(div, Number(p.opts.points) || 1);
            plotTools(s, p, reg, div);
            if (!div.__smWired && div.on) {
                div.__smWired = true;
                div.on("plotly_click", (ev) => drill(div.__smPanel, ev));
                div.on("plotly_hover", (ev) => pairHover(div, ev));
                div.on("plotly_unhover", () => pairCardLeave());
                div.on("plotly_afterplot", () => greyEye(div));
            }
            greyEye(div);
            // Too many bars to name in half the row: the two plots go one under the other.
            const wide = Boolean(((div.layout && div.layout.meta) || {}).smWide);
            reg.block.classList.toggle("is-crowded", wide);
            level(s);
            done();
        }).catch((err) => {
            host.textContent = "";
            host.append(h("p.sm-figure-error", null, err.message));
            done();
        });
    }

    /** A significance cut's grey (SCIMAP Pro's "greyed" legend group: the squares that do not pass, painted over
     *  their colour): a small eye beside its key that lifts the grey, to see the trend under it, and puts it back.
     *  The download follows (`hiddenGroups` names the grey; the server draws without the cut). */
    const GREYED = "greyed";
    function greyEye(div) {
        const group = (div.data || []).map((t, i) => [t, i]).filter(([t]) => t.legendgroup === GREYED);
        const item = group.length ? Array.from(div.querySelectorAll(".legend .traces")).find((g) => {
            const d = g.__data__;
            const t = d && d[0] && d[0].trace;
            return t && t.legendgroup === GREYED;
        }) : null;
        const text = item && item.querySelector(".legendtext");
        let eye = div.__smEye;
        if (!text) {
            if (eye) eye.hidden = true;
            return;
        }
        if (!eye || !eye.isConnected) {
            eye = h("button.sm-grey-eye", { type: "button" });
            eye.addEventListener("click", (e) => {
                e.stopPropagation();
                const indices = (div.data || []).map((t, i) => (t.legendgroup === GREYED ? i : -1)).filter((i) => i >= 0);
                const lifted = indices.every((i) => div.data[i].visible === "legendonly" || div.data[i].visible === false);
                window.Plotly.restyle(div, { visible: lifted ? true : "legendonly" }, indices);
            });
            div.append(eye);
            div.__smEye = eye;
        }
        const lifted = group.every(([t]) => t.visible === "legendonly" || t.visible === false);
        eye.hidden = false;
        eye.classList.toggle("is-lifted", lifted);
        eye.setAttribute("aria-pressed", String(lifted));
        const tip = lifted ? "Gray out the squares that are not significant" : "Show the colors under the gray: the trend, not a result";
        eye.setAttribute("aria-label", tip);
        eye.setAttribute("data-tooltip", tip);
        eye.replaceChildren(icon(lifted ? "eyeOff" : "eye", "xs"));
        // Before the key's swatch: a key that ends at the figure's edge leaves no room after its words.
        const r = item.getBoundingClientRect(), t = text.getBoundingClientRect(), d = div.getBoundingClientRect();
        eye.style.left = Math.round(r.left - d.left - 22) + "px";
        eye.style.top = Math.round(t.top - d.top + t.height / 2) + "px";
    }

    // -- pickers -----------------------------------------------------------

    // The chip that opened a picker, drawn again after the plot changed.
    function chipFor(s, p, key) {
        return () => document.querySelector('[data-sm-opt="' + s.cell.id + "/" + p.id + "/" + key + '"]');
    }

    /** `only`: the choices to offer, of the control's (Cell polarization: what the step tested for the marker shown). */
    function onePicker(anchor, s, p, key, reanchor, only, shown) {
        const c = control(s, key);
        const keep = Array.isArray(only) ? new Set(only.map(String)) : null;
        const choices = keep ? c.choices.filter((v) => keep.has(String(v))) : c.choices;
        window.ScimapUi.pickList(anchor, { title: c.label, noun: c.noun || "values", reanchor: reanchor || chipFor(s, p, key),
            items: choices.map((v) => ({ value: v, label: choiceLabel(c, v) })),
            value: shown || effective(s, p, key), onChange: (v) => setOpt(s.cell.id, p.id, key, v === "" && !NOTHING.has(key) ? null : v) });
    }

    /** A `pair` control's two sides as chosen, [A, B]. */
    function pairSides(s, p, key) {
        const c = control(s, key);
        return String(effective(s, p, key) || "").split(c.separator);
    }

    /** One side of a `pair` control: A offers every type in a pair the step has, B the ones it has with A. Another A
     *  keeps B where the step has the two together, else takes the first it has. */
    function sidePicker(anchor, s, p, key, side, reanchor) {
        const c = control(s, key);
        const [a, b] = pairSides(s, p, key);
        const pairs = c.choices.map((k) => String(k).split(c.separator));
        const withOf = (one) => [...new Set(pairs.filter((x) => x.includes(one)).map((x) => (x[0] === one ? x[1] : x[0])))];
        const every = [...new Set(pairs.flat())];
        window.ScimapUi.pickList(anchor, { title: side === "a" ? "Cell type A" : "Cell type B", noun: "cell types", reanchor,
            items: side === "a" ? every : withOf(a), value: side === "a" ? a : b,
            onChange: (v) => {
                if (!v) return;
                const has = side === "a" ? withOf(v) : [];
                const two = side === "b" ? [a, v] : [v, has.includes(b) ? b : has.find((x) => x !== v) || has[0]];
                setOpt(s.cell.id, p.id, key, two.join(c.separator));
            } });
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

    /** A trace's name in the data: a long image name is drawn short in the key (server figures.image_names). */
    const traceName = (t) => (t.meta && t.meta.smName) || t.name;

    /** The categories a click or hover on a heatmap cell names: x, y and the series. */
    function pointVals(pt) {
        const horizontal = pt.data && pt.data.orientation === "h";
        return { x: bareCategory(horizontal ? pt.y : pt.x), y: bareCategory(horizontal ? pt.x : pt.y),
            series: pt.data && traceName(pt.data), name: typeof pt.text === "string" ? pt.text : undefined };
    }

    /** `[head, said]`: the pair a cell names in words ("CD8 T cell next to B cell") and, for interaction, its
     *  number said in words (the log2 ratio of neighbors to chance); `said` is "" otherwise. */
    function pointHeading(s, view, vals, value) {
        const axes = view.axes || {};
        const tool = s.cell.tool;
        const row = rowPair(s, view, vals);
        let head;
        if (row) head = (row.from || "Every cell type") + (tool === "distance" ? " → " : " next to ") + (row.to || "every cell type") + " · " + row.image;
        else {
            const parts = [];
            if (axes.name && vals.name) parts.push(vals.name);
            if (axes.y && vals.y !== undefined) parts.push(String(vals.y));
            if (axes.x && vals.x !== undefined) parts.push(String(vals.x));
            head = parts.join(tool === "interaction" ? " next to " : axes.x && axes.x.role === "to" ? " → " : " · ");
            if (axes.series && vals.series) head += " · " + vals.series;
        }
        let said = "";
        if (tool === "polarization" && typeof value === "number" && isFinite(value)) {
            said = (Math.abs(value) < 0.005 ? "Points neither way" : "Points " + (value > 0 ? "toward" : "away from") + " the target")
                + " (effect " + (value > 0 ? "+" : "−") + fmt(Math.abs(value)) + ")";
        }
        if (tool === "interaction" && typeof value === "number" && isFinite(value)) {
            said = (Math.abs(value) < 0.05 ? "About as often as chance" : (value > 0 ? "More" : "Fewer") + " neighbors than chance")
                + " (log2 " + (value > 0 ? "+" : "−") + fmt(Math.abs(value)) + ")";
        }
        return [head, said];
    }

    /** The view a step shows for `viewId`: a Tissue map is the Image overlay where an image is linked
     *  (server/views.py `_in_place`). */
    function inPlace(s, viewId) {
        const ids = new Set((s.catalogue.views || []).map((v) => v.id));
        return viewId === "tissue" && !ids.has("tissue") && ids.has("overlay") ? "overlay" : viewId;
    }

    /** The heatmap's "See in tissue" action, when the step can show its pair on the tissue. */
    function pairAction(s, view) {
        const ids = new Set((s.catalogue.views || []).map((v) => v.id));
        return (view.actions || []).find((a) => a.pair && ids.has(inPlace(s, a.view))) || null;
    }

    /** By image (Cell-cell interaction, Spatial distance): each row is a pair, as SCIMAP Pro labels it, each column an
     *  image. `{from, to, image}`, the row split where both halves are cell types; null for other heatmaps. */
    function rowPair(s, view, vals) {
        const a = (view.actions || []).find((x) => x.pair === "row");
        if (!a || typeof vals.y !== "string") return null;
        const kinds = ((control(s, "pair_from") || {}).choices || []).filter((k) => k !== "*").map(String);
        for (const k of kinds) {
            // "A next to B"; "A to B", a distance's; "A-B" from a SCIMAP Pro before it said so, and on a graph with a direction.
            for (const between of [" next to ", " to ", "-"]) {
                const to = vals.y.slice(k.length + between.length);
                if (vals.y.startsWith(k + between) && kinds.includes(to)) {
                    return { from: k, to, image: vals.x === undefined ? null : String(vals.x) };
                }
            }
        }
        return null;
    }

    function actionFits(s, a, vals) {
        const ids = new Set((s.catalogue.views || []).map((v) => v.id));
        if (a.view && !ids.has(inPlace(s, a.view))) return false;
        if (a.pair === "row") return Boolean(rowPair(s, { actions: [a] }, vals));
        return !Object.values(a.set || {}).some((axis) => typeof axis === "string" && vals[axis] === undefined);
    }

    /** What a menu entry or the hover card's button does: the panel to the action's view with the clicked
     *  categories set. "See in tissue" also keeps the heatmap as it was (`back`), for Back to heatmap. */
    function runAction(s, p, a, vals) {
        pairCardClose();
        const opts = Object.assign({}, p.opts);
        const row = a.pair === "row" ? rowPair(s, { actions: [a] }, vals) : null;
        if (row) {
            opts.pair_from = row.from;
            opts.pair_to = row.to;
            if (row.image && window.ScimapImagePick) window.ScimapImagePick.set(row.image);
        } else {
            Object.entries(a.set || {}).forEach(([opt, axis]) => {
                const c = control(s, opt);
                if (!axis) delete opts[opt];
                // `{value}`: a setting the action always makes (At the contact opens the map with Contacts on).
                else if (typeof axis === "object") opts[opt] = axis.value;
                else opts[opt] = c && c.type === "multi" ? [String(vals[axis])] : String(vals[axis]);
                // The maps draw the notebook's one current image: the clicked one becomes it.
                if (opt === "image" && typeof axis === "string" && window.ScimapImagePick) window.ScimapImagePick.set(String(vals[axis]));
            });
        }
        const patch = { view: a.view ? inPlace(s, a.view) : p.view, opts };
        if (a.pair || a.back) patch.back = { view: p.view, opts: Object.assign({}, p.opts) };
        update(s.cell.id, p.id, patch);
    }

    /** Back to the heatmap a pair map was opened from, as it was left. */
    function backButton(s, p) {
        return h("button.sm-btn.sm-btn-sm.sm-emb-back", { type: "button", title: "Back to " + viewOf(s, p.back.view).name,
            onclick: () => update(s.cell.id, p.id, { view: p.back.view, opts: Object.assign({}, p.back.opts || {}), back: null }) },
            icon("chevL", "xs"), h("span", null, viewOf(s, p.back.view).icon === "grid" ? "Back to heatmap" : "Back"));
    }

    // -- the hover card on a pair heatmap --------------------------------------
    //
    // plotly's own label follows the cursor and cannot hold a button. On a heatmap whose pair can be seen in the
    // tissue, its lines move into a card fixed to the hovered cell, with "See in tissue"; the card stays while the
    // pointer travels onto it. A click still opens the menu, which has the same action first.

    const CARD_OPEN_MS = 120;
    const CARD_CLOSE_MS = 180;
    // Another cell while a card is open: the card moves only once the pointer rests there, so the way onto the
    // card can cross other cells.
    const CARD_SWITCH_MS = 320;
    let card = null;

    function pairCardClose() {
        if (!card) return;
        clearTimeout(card.openTimer);
        clearTimeout(card.closeTimer);
        clearTimeout(card.switchTimer);
        if (card.el) card.el.remove();
        if (card.ring) card.ring.remove();
        document.removeEventListener("keydown", card.onKey, true);
        window.removeEventListener("scroll", card.onScroll, true);
        card = null;
    }

    function pairCardLeave() {
        if (!card) return;
        clearTimeout(card.openTimer);
        clearTimeout(card.closeTimer);
        clearTimeout(card.switchTimer);
        if (!card.el) { pairCardClose(); return; }
        card.closeTimer = setTimeout(() => { if (card && !card.over) pairCardClose(); }, CARD_CLOSE_MS);
    }

    /** The lines plotly drew for the hovered point (its label is hidden on these heatmaps, not removed). */
    function hoverLines(div) {
        const text = div.querySelector(".hoverlayer .hovertext text.nums");
        if (!text) return [];
        const lines = text.querySelectorAll("tspan.line");
        return (lines.length ? Array.from(lines) : [text]).map((n) => n.textContent.trim()).filter(Boolean);
    }

    /** The hovered cell's box on the page, from the axes plotly hands with the point; null if it cannot say. */
    function cellBox(div, pt) {
        try {
            const xa = pt.xaxis, ya = pt.yaxis;
            const idx = Array.isArray(pt.pointNumber) ? pt.pointNumber : null;
            if (!xa || !ya || !idx) return null;
            const box = div.getBoundingClientRect();
            const xi = idx[1], yi = idx[0];
            const x0 = xa.l2p(xi - 0.5), x1 = xa.l2p(xi + 0.5), y0 = ya.l2p(yi - 0.5), y1 = ya.l2p(yi + 0.5);
            if (![x0, x1, y0, y1].every(isFinite)) return null;
            return { left: box.left + xa._offset + Math.min(x0, x1), right: box.left + xa._offset + Math.max(x0, x1),
                top: box.top + ya._offset + Math.min(y0, y1), bottom: box.top + ya._offset + Math.max(y0, y1) };
        } catch (_) {
            return null;
        }
    }

    /** Where the card goes: off the heatmap's cells, so every other cell can still be hovered. Right of the
     *  drawn cells, else left of them, in line with the hovered row; else under or over them, in line with its
     *  column; else beside the cell. Always on the screen. */
    function cardPlace(div, box, w, hgt) {
        const gap = 8, edge = 8, W = window.innerWidth, H = window.innerHeight;
        const layer = div.querySelector(".heatmaplayer");
        const r = layer && layer.getBoundingClientRect();
        const cells = r && r.width && r.height ? r : null;
        const rowTop = Math.max(edge, Math.min(box.top, H - hgt - edge));
        const colLeft = Math.max(edge, Math.min(box.left, W - w - edge));
        if (cells) {
            if (cells.right + gap + w <= W - edge) return { left: cells.right + gap, top: rowTop };
            if (cells.left - gap - w >= edge) return { left: cells.left - gap - w, top: rowTop };
            if (cells.bottom + gap + hgt <= H - edge) return { left: colLeft, top: cells.bottom + gap };
            if (cells.top - gap - hgt >= edge) return { left: colLeft, top: cells.top - gap - hgt };
        }
        let left = box.right + gap;
        if (left + w > W - edge) left = Math.max(edge, box.left - gap - w);
        return { left, top: rowTop };
    }

    function pairHover(div, ev) {
        const where = div.__smPanel;
        const s = where && step(where.cellId);
        const p = s && panelOf(s, where.panelId);
        const pt = ev && ev.points && ev.points[0];
        const view = p && viewOf(s, p.view);
        const a = view && pairAction(s, view);
        const vals = a && pt ? pointVals(pt) : null;
        // A click's menu has the pair and its actions: the card stays out from under it.
        if (drillAnchor && drillAnchor.classList.contains("is-open")) return;
        const fits = Boolean(vals && actionFits(s, a, vals));
        // plotly's label is hidden only where the card takes its place.
        div.classList.toggle("sm-pair-hover", fits);
        if (!fits) { pairCardLeave(); return; }
        const key = where.cellId + "/" + where.panelId + "/" + vals.x + "/" + vals.y;
        if (card && card.key === key) { clearTimeout(card.closeTimer); clearTimeout(card.switchTimer); return; }
        if (card && card.el) {
            clearTimeout(card.closeTimer);
            clearTimeout(card.switchTimer);
            card.switchTimer = setTimeout(() => {
                if (!card || card.over) return;
                pairCardClose();
                pairHover(div, ev);
            }, CARD_SWITCH_MS);
            return;
        }
        pairCardClose();
        const e = ev.event || {};
        card = { key, over: false, el: null, onKey: null };
        card.openTimer = setTimeout(() => {
            if (!card || card.key !== key || !div.isConnected) return;
            const value = pt.z !== undefined ? pt.z : null;
            const [head, said] = pointHeading(s, view, vals, value);
            // plotly's lines, less the two that name the pair (the card's title says it).
            const named = new Set([vals.x, vals.y].map((v) => String(v)));
            const lines = hoverLines(div).filter((l, i) => {
                const at = l.indexOf(": ");
                return l !== head && l !== said && !(i < 2 && at > 0 && named.has(String(bareCategory(l.slice(at + 2)))));
            });
            // A count plotly was handed as a float ("768.0") reads as the count.
            // So does a count plotly wrote in exponent form ("1.075e+4").
            const tidy = (v) => {
                const s = v.trim();
                if (/^-?\d+(\.0+)?$/.test(s)) return Number(s).toLocaleString();
                if (/^-?\d+(\.\d+)?e\+\d+$/i.test(s)) return Math.round(Number(s)).toLocaleString();
                return v;
            };
            const rows = lines.map((l) => {
                const at = l.indexOf(": ");
                return at > 0 ? [h("span.sm-pair-card-k", null, l.slice(0, at)), h("span.sm-pair-card-v", null, tidy(l.slice(at + 2)))]
                    : [h("span.sm-pair-card-line", null, l)];
            });
            const go = h("button.sm-btn.sm-btn-primary.sm-btn-sm", { type: "button", onclick: () => runAction(s, p, a, vals) },
                icon("image", "xs"), h("span", null, a.label || "See in tissue"));
            const el = h("div.sm-pair-card", { role: "dialog", "aria-label": head },
                h("div.sm-pair-card-head", null, head),
                said ? h("div.sm-pair-card-said" + (typeof value === "number" && value < 0 ? ".is-fewer" : ""), null, said) : null,
                rows.length ? h("div.sm-pair-card-rows", null, ...[].concat(...rows)) : null,
                h("div.sm-pair-card-foot", null, go, h("span.sm-pair-card-hint", null, "or click the cell")));
            el.addEventListener("mouseenter", () => {
                if (card) { card.over = true; clearTimeout(card.closeTimer); clearTimeout(card.switchTimer); }
            });
            el.addEventListener("mouseleave", () => { if (card) { card.over = false; pairCardLeave(); } });
            (document.getElementById("sm_workspace") || document.body).append(el);
            card.el = el;
            card.onKey = (k) => { if (k.key === "Escape") pairCardClose(); };
            document.addEventListener("keydown", card.onKey, true);
            // Fixed on the screen: once the page scrolls it no longer points at the cell.
            card.onScroll = () => pairCardClose();
            window.addEventListener("scroll", card.onScroll, true);
            const cell = cellBox(div, pt);
            const box = cell || { left: e.clientX || 0, right: e.clientX || 0, top: e.clientY || 0, bottom: e.clientY || 0 };
            // The hovered cell outlined, so the card's numbers point at one cell.
            if (cell) {
                card.ring = h("div.sm-pair-ring", { "aria-hidden": "true" });
                Object.assign(card.ring.style, { left: cell.left + "px", top: cell.top + "px",
                    width: cell.right - cell.left + "px", height: cell.bottom - cell.top + "px" });
                (document.getElementById("sm_workspace") || document.body).append(card.ring);
            }
            el.style.left = "0px";
            el.style.top = "0px";
            const at = cardPlace(div, box, el.offsetWidth, el.offsetHeight);
            el.style.left = at.left + "px";
            el.style.top = at.top + "px";
        }, CARD_OPEN_MS);
    }

    function drill(where, ev) {
        const s = step(where.cellId);
        const p = panelOf(s, where.panelId);
        const pt = ev && ev.points && ev.points[0];
        if (!s || !p || !pt) return;
        const view = viewOf(s, p.view);
        const axes = view.axes || {};
        if (!Object.keys(axes).length) return;
        const vals = pointVals(pt);
        const tool = s.cell.tool;
        const value = pt.z !== undefined ? pt.z : (axes.y || axes.name ? null : vals.y);
        const items = [];
        const [head, said] = pointHeading(s, view, vals, value);
        items.push({ label: head + (said || value === null || value === undefined || value === "" ? "" : "   " + fmt(value)), heading: true });
        if (said) items.push({ label: said, heading: true });
        const fill = (text) => String(text).replace(/\{(\w+)\}/g, (_, a) => (vals[a] === undefined ? "" : String(vals[a])));
        (view.actions || []).forEach((a) => {
            if (!actionFits(s, a, vals)) return;
            items.push({ label: fill(a.label), icon: a.pair ? "image" : a.view ? (viewOf(s, inPlace(s, a.view)).icon || "grid") : "check",
                onSelect: () => runAction(s, p, a, vals) });
        });
        // What an action above already narrows (from, by this axis) is not
        // offered again as a plain "Only".
        const covered = new Set();
        (view.actions || []).forEach((a) => Object.entries(a.set || {}).forEach(([opt, axis]) => {
            if (axis && !a.view) covered.add(opt + ":" + axis);
        }));
        const tissue = new Map();
        ["y", "x", "series", "name"].forEach((axis) => {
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
        // Both kinds of a pair are one look at the tissue, not two; where the pair itself can be seen in the
        // tissue ("See in tissue"), that is the look.
        if (!pairAction(s, view)) tissue.forEach((values, column) => items.push({ label: (values.length > 1 ? "Show both" : "Show " + values[0]) + " in the tissue", icon: "image",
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
        pairCardClose();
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
            if ((t.visible === "legendonly" || t.visible === false) && t.name != null && t.name !== "") names.add(String(traceName(t)));
        });
        return Array.from(names);
    }

    function download(anchor, s, p) {
        s.ctx.figureMenu(anchor, s.cell, entryFor(s, p));
    }

    /** Where every scrolling box above `node` (and the page) stands, and a function that puts them back:
     *  leaving fullscreen returns to the spot it was entered from. */
    function scrollSpot(node) {
        const spots = [];
        for (let el = node && node.parentElement; el; el = el.parentElement) {
            if (el.scrollHeight > el.clientHeight || el.scrollWidth > el.clientWidth) spots.push([el, el.scrollTop, el.scrollLeft]);
        }
        const wx = window.scrollX, wy = window.scrollY;
        const back = () => {
            spots.forEach(([el, top, left]) => { if (el.isConnected) { el.scrollTop = top; el.scrollLeft = left; } });
            if (window.scrollX !== wx || window.scrollY !== wy) window.scrollTo(wx, wy);
        };
        // Once now and once after the plot has been laid out again at its own size.
        return () => { back(); requestAnimationFrame(() => { back(); requestAnimationFrame(back); }); };
    }

    function fullscreen(reg, force) {
        const on = force === undefined ? !reg.full : Boolean(force);
        if (on === Boolean(reg.full)) return;
        const block = reg.block;
        if (on) {
            reg.scrollBack = scrollSpot(block);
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
            if (reg.scrollBack) reg.scrollBack();
            reg.scrollBack = null;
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
                values(t).forEach((row, i) => row.forEach((v, j) => rows.push([traceName(t) || "panel " + (k + 1), y[i], x[j], v])));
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
                cats.forEach((c, i) => rows.push([traceName(t) || "", c, vals[i]]));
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
        const map = view.kind === "embedding" ? scatterOf(cellId, panelId) : null;
        const squares = map && map.places && map.placesSpec() ? map.places.csv() : null;
        if (squares) {
            window.ScimapPlots.csv(((s.run.effective || {}).label || s.cell.tool) + "_" + p.view + ".csv", squares[0], squares[1]);
            return true;
        }
        if (view.kind === "table" || view.kind === "embedding" || view.kind === "related") return false;
        if (view.kind === "markers") {
            if (!s.hooks.markersCsv) return false;
            const [head, rows] = s.hooks.markersCsv(markerOpts(view, p));
            window.ScimapPlots.csv(((s.run.effective || {}).label || s.cell.tool) + "_" + p.view + ".csv", head, rows);
            return true;
        }
        const entry = await fetchEntry(s, p);
        if (view.kind === "rows" || (entry && entry.table && entry.figure)) {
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
            || (p.view === "embedding" && s.hooks && s.hooks.instance ? s.hooks.instance(panelId) : null);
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
        grid, step, viewOf, control, NOTHING, effective, valueOf, choiceLabel, multiText, setView, show, setOpt, setOpts, keep, reset, add, remove,
        select, setPicking, watch, current, nth, forget, firstPanel, csv, call, download, multiPicker, onePicker, pairSides, sidePicker,
        selected: () => selected, WIDE, scatterOf, entryOf, drawnKey, adopt, focus, entryFor,
    };
})();
