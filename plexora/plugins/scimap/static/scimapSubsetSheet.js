// SCIMAP notebook: Subsets, a full-screen sheet (ScimapSheet) over the notebook.
//
// The notebook's subsets as a tree: All cells on top, each subset beneath the one it is taken
// from, keeping its parent's cells that meet its own filter. Select a node to edit its filter on
// the left (scimapSubsetFilter.js); every count in the tree, and the cells on the floating tissue
// map (scimapSubsetMap.js), follow each change. A subset is only a definition until it is used
// for analysis: then its Subset step builds it once, and steps can work on it.
//
// The tree is saved as a whole (set_subsets) a moment after each change, and undo sends it back
// as it was. Counts come from SCIMAP Pro (tl.subsetTree) through subsets/evaluate, with the
// page's tree as it stands, saved or not.
//
// ScimapSubsetSheet.open(ws, { origin, node })   ScimapSubsetSheet.available(ws) -> bool
window.ScimapSubsetSheet = (function () {
    "use strict";

    const { h, icon } = window.ScimapDom;
    const F = () => window.ScimapSubsetFilter;
    const UI = () => window.ScimapUi;
    const ROOT = "__all";
    const NODE_W = 216, NODE_H = 88, COL = 240, ROW = 132;
    const RM = window.matchMedia ? window.matchMedia("(prefers-reduced-motion: reduce)") : { matches: false };
    const dur = (ms) => (RM.matches ? 0 : ms);
    const EASE = "cubic-bezier(.2,0,0,1)", EASE_OUT = "cubic-bezier(.16,1,.3,1)";
    const fmt = (n) => (n === null || n === undefined ? "–" : Number(n).toLocaleString());
    const pct = (v) => (v === null || v === undefined ? "" : v >= 0.995 ? "100%" : v < 0.001 && v > 0 ? "<0.1%" : (v * 100).toFixed(v < 0.1 ? 1 : 0) + "%");

    let open_ = null;

    // What is open (the sheet, the selected subset, its panel's part), kept for a reload of the page.
    const KEY = (nbId) => "scimap.subsets.open." + nbId;
    function keep(nbId, state) {
        try { if (state) sessionStorage.setItem(KEY(nbId), JSON.stringify(state)); else sessionStorage.removeItem(KEY(nbId)); } catch (err) { /* not kept */ }
    }
    /** The page was reloaded with the sheet open: it opens again where it was. */
    function restore(ws) {
        let state = null;
        try { state = JSON.parse(sessionStorage.getItem(KEY(ws.notebookId)) || "null"); } catch (err) { state = null; }
        if (!state || !available(ws) || open_) return;
        open(ws, { node: state.sel || null, panel: state.panel || null, again: true });
    }

    // Element.append() writes null as the text "null"; h() skips it. This does as h() does.
    const put = (el, ...kids) => el.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));

    function available(ws) {
        return Boolean(ws && ws.view && ws.view.subsets && ws.view.subsets.tree);
    }

    function wire(node) {
        const out = { id: node.id, parent: node.parent || null, name: node.name, expr: node.expr || null };
        if (Array.isArray(node.markers)) out.markers = node.markers.slice();
        if (node.note) out.note = node.note;
        if (node.system) out.system = true;
        return out;
    }

    function newId() {
        const a = new Uint8Array(4);
        (window.crypto || {}).getRandomValues ? window.crypto.getRandomValues(a) : a.forEach((_, i) => { a[i] = Math.random() * 256; });
        return "s_" + Array.from(a, (b) => b.toString(16).padStart(2, "0")).join("");
    }

    const LAST_NODE = "plexora:scimap-subset-node:";
    function lastNode(nbId) {
        try { return localStorage.getItem(LAST_NODE + nbId) || null; } catch (_) { return null; }
    }

    function open(ws, options) {
        if (open_) { open_.focusNode(options && options.node); return open_; }
        const o = options || {};
        const nbId = ws.notebookId;
        if (window.ScimapApi) window.ScimapApi.usage(nbId, "subset_tree");
        const S = {
            nodes: ((ws.view.subsets || {}).nodes || []).map((n) => Object.assign(wire(n), { cell: n.cell || null })),
            // Without a node to show, the subset last looked at (owner 2026-12-04: the sheet keeps its place).
            sel: o.node || lastNode(nbId), unlocked: new Set(), browser: null, confirm: null, counts: { total: (ws.view.working || {}).n_cells || null, nodes: {} },
            summaries: new Map(), undo: [], redo: [], fields: new Map(), seq: 0, closed: false, error: "",
            collapsed: new Set(), lastView: ws.view,
        };
        if (S.sel && !S.nodes.some((n) => n.id === S.sel)) S.sel = null;

        // -- the page --------------------------------------------------------------------------

        const title = window.ScimapSheet.title(icon("filter"), "Subsets", "",
            ws.compass("subset", { before: () => api.close() }));
        const undoBtn = h("button.sb-head-btn", { type: "button", "aria-label": "Undo", "data-tooltip": "Undo (⌘Z)", onclick: () => undo() }, icon("undo", "xs"));
        const redoBtn = h("button.sb-head-btn", { type: "button", "aria-label": "Redo", "data-tooltip": "Redo (⇧⌘Z)", onclick: () => redo() }, icon("redo", "xs"));
        const saving = h("span.sb-saving", { "aria-live": "polite" });
        const done = h("button.sb-btn.is-primary.sb-done", { type: "button", onclick: () => api.close() }, "Done");
        const head = [title, h("span.sb-grow"), saving, undoBtn, redoBtn, h("span.sb-head-rule"), done];

        const card = h("aside.sb-card", { "aria-label": "The selected subset" });
        const grid = h("div.sb-grid");
        const edges = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        edges.setAttribute("class", "sb-edges");
        const world = h("div.sb-world", null, edges);
        const canvas = h("div.sb-canvas", { tabindex: "-1" }, grid, world);
        const zoomBar = h("div.sb-zoom", null,
            h("button.sb-zbtn", { type: "button", "aria-label": "Zoom in", onclick: () => zoomBy(1.25) }, icon("plus", "xs")),
            h("button.sb-zbtn", { type: "button", "aria-label": "Zoom out", onclick: () => zoomBy(0.8) }, icon("minus", "xs")),
            h("button.sb-zbtn", { type: "button", "aria-label": "Fit the tree", "data-tooltip": "Fit (F)", onclick: () => fit(true) }, icon("fit", "xs")));
        const stage = h("div.sb-stage", null, canvas, zoomBar);
        const body = h("div.sb-main", null, card, stage);

        const sheet = window.ScimapSheet.open(ws, {
            label: "Subsets", cls: "sb-sheet", origin: o.origin, head, body,
            closeTo: () => { const b = document.querySelector('.sm-tbtn[data-guide="tool:subset"]'); return b && b.offsetParent ? b : null; },
            onEscape: (e) => {
                if (S.browser) { S.browser.close(); return true; }
                if (S.confirm) { S.confirm.cancel(); return true; }
                if (renaming) { renaming.cancel(); return true; }
                if (S.sel) { select(null); return true; }
                return false;
            },
            onClose: () => { cancelReopen(); if (S.browser) S.browser.close(); flush(); S.closed = true; clearInterval(poll); keep(nbId, null); },
            onClosed: () => { if (map) map.destroy(); open_ = null; ws.apply(ws.view); },
        });

        // -- tree: d3 lays it out top down; nodes are divs over one SVG of edges ---------------

        const zoom = d3.zoom().scaleExtent([0.25, 2])
            .filter((e) => !e.target.closest(".sb-node") || e.type === "wheel")
            .on("zoom", (e) => {
                const t = e.transform;
                world.style.transform = `translate(${t.x}px,${t.y}px) scale(${t.k})`;
                const g = 20 * t.k * (t.k < 0.55 ? 2 : 1);
                grid.style.backgroundSize = `${g}px ${g}px`;
                const m = (v) => (((v + 48) % g) + g) % g;
                grid.style.transform = `translate3d(${m(t.x)}px, ${m(t.y)}px, 0)`;
            });
        const canvasSel = d3.select(canvas).call(zoom).on("dblclick.zoom", null);
        canvas.addEventListener("click", (e) => { if (!e.target.closest(".sb-node") && !dragging) select(null); });
        let lastPos = {}, dragging = false, renaming = null, arrive = sheet.grew ? 200 : 0, reopen = 0;

        const curve = (s, t) => {
            const x1 = s.x + NODE_W / 2, y1 = s.y + NODE_H, x2 = t.x + NODE_W / 2, y2 = t.y, ym = (y1 + y2) / 2;
            return `M${x1},${y1}C${x1},${ym} ${x2},${ym} ${x2},${y2}`;
        };
        const stub = (s) => curve(s, { x: s.x, y: s.y + NODE_H });

        function find(id) { return S.nodes.find((n) => n.id === id) || null; }
        function childrenOf(id) { return S.nodes.filter((n) => (n.parent || ROOT) === id); }
        function pathOf(id) {
            const out = []; let n = find(id); const seen = new Set();
            while (n && !seen.has(n.id)) { seen.add(n.id); out.unshift(n); n = find(n.parent); }
            return out;
        }
        function isUnder(id, ancestor) { return pathOf(id).some((n) => n.id === ancestor); }
        function descendants(id) {
            const out = []; const todo = [id];
            while (todo.length) { const c = todo.pop(); childrenOf(c).forEach((k) => { out.push(k); todo.push(k.id); }); }
            return out;
        }

        function layoutData() {
            const conv = (n) => ({ id: n.id, n, children: S.collapsed.has(n.id) ? [] : childrenOf(n.id).map(conv) });
            return { id: ROOT, children: childrenOf(ROOT).map(conv) };
        }

        // What the notebook knows of each node: built, saved, its step's state.
        function facts(id) {
            const view = ((ws.view.subsets || {}).nodes || []).find((n) => n.id === id) || {};
            const node = find(id) || {};
            const cell = node.cell ? (ws.view.notebook.cells || []).find((c) => c.id === node.cell) : null;
            const state = cell ? cell.state : null;
            let status = view.status || "lazy";
            if (state === "queued" || state === "running") status = "running";
            else if (state === "outdated" && status !== "lazy") status = "outdated";
            else if (state === "failed" && status === "lazy") status = "failed";
            const sameExpr = view.id && JSON.stringify(view.expr || null) === JSON.stringify(node.expr || null);
            return { status, view, cell, users: view.users || 0, dataId: view.data_id || null, saved: sameExpr };
        }
        /** Whether a node is the data in use for analysis (the top bar's, new steps'), made or being made. */
        function inUse(id) {
            const current = ws.dataCurrent || (ws.view.notebook || {}).data_current || "main";
            if (id === ROOT) return current === "main";
            const node = find(id) || {};
            const dataId = facts(id).dataId || (node.cell ? "d_" + node.cell : null) || (node.system ? node.data : null);
            return Boolean(dataId) && dataId === current;
        }
        const inUseTag = () => h("span.sb-inuse", { "data-tooltip": "The data in use for analysis: new steps start on it" }, "In use");
        /** What one feature is called on this data: a marker, or a gene on counts. */
        const feature = () => {
            const t = ws.view.data_type || {};
            return /^st-/.test(String(t.mode || "")) || t.raw_counts ? "gene" : "marker";
        };
        const parentTag = () => h("span.sb-parent", null, "Parent");
        /** A box's tags, beside its count: on the name's line they left "Pass…" of "Passed quality". */
        const tags = (id) => inUse(id) || above === id ? h("span.sb-tags", null, inUse(id) ? inUseTag() : null, above === id ? parentTag() : null) : null;
        const STATUS = {
            lazy: ["Not built", "A definition: counted as you go, nothing is copied until it is used."],
            unsaved: ["Not saved", "Built in the notebook's folder for the steps on it; Save to keep it among your files."],
            saved: ["Saved", "Kept among your files."],
            outdated: ["Out of date", "Its filter, or one above it, changed since it was built; it is rebuilt before the next step on it runs."],
            running: ["Building", "Its Subset step is running."],
            failed: ["Failed", "Its Subset step failed; open the step for the reason."],
        };

        function nodeHTML(el, d) {
            el.textContent = "";
            if (d.data.id === ROOT) {
                el.className = "sb-node is-root" + (S.sel || startParent() ? " is-onpath" : " is-sel") + (above === ROOT ? " is-parent" : "");
                const images = (ws.view.working || {}).images || [];
                el.append(h("div.sb-nm", null, icon("database", "xs"), h("span.sb-name", null, "All cells")),
                    h("div.sb-count", null, h("b", null, fmt(S.counts.total)), tags(ROOT)),
                    h("div.sb-bar"),
                    h("div.sb-rule.is-muted", null, (images.length > 1 ? images.length + " images · " : "") + (childrenOf(ROOT).length ? childrenOf(ROOT).length + " subset" + (childrenOf(ROOT).length === 1 ? "" : "s") + " below" : "add a subset below")),
                    addButton(ROOT));
                return;
            }
            const n = d.data.n;
            const c = S.counts.nodes[n.id] || {};
            const f = facts(n.id);
            const kids = childrenOf(n.id).length;
            const shut = S.collapsed.has(n.id);
            const err = c.error;
            el.className = "sb-node sb-st-" + f.status + ((S.sel || startParent()) === n.id ? " is-sel" : "") + (onPath.has(n.id) ? " is-onpath" : "") + (above === n.id ? " is-parent" : "")
                + (err ? " is-error" : "") + (n.system ? " is-system" : "");
            const [word, tip] = STATUS[f.status] || STATUS.lazy;
            put(el,
                h("div.sb-nm", null, h("span.sb-name", null, n.name),
                    f.users ? h("span.sb-users", { "data-tooltip": f.users + " step" + (f.users === 1 ? "" : "s") + " work on it" }, icon("play", "xs"), String(f.users)) : null,
                    h("span.sb-mark", { "data-tooltip": word + ": " + tip, "aria-label": word })),
                h("div.sb-count", null, h("b", null, err ? "–" : fmt(c.kept)), h("span", null, err ? "" : pct(c.share)), tags(n.id)),
                h("div.sb-bar", null, h("i", { style: { width: err || c.share === undefined || c.share === null ? "0%" : Math.max(1, Math.round(c.share * 100)) + "%" } })),
                h("div.sb-rule" + (n.expr ? "" : ".is-muted"), { "data-tooltip": err || null }, err ? err
                    : said(n.expr) + (keptOf(n.id) ? " · " + keptOf(n.id).length + " " + feature() + "s" : "")),
                kids ? h("button.sb-fold" + (shut ? ".is-shut" : ""), { type: "button", "aria-label": shut ? "Expand" : "Collapse",
                    onclick: (e) => { e.stopPropagation(); shut ? S.collapsed.delete(n.id) : S.collapsed.add(n.id); draw(); } },
                shut ? "+" + descendants(n.id).length : icon("minus", "xs")) : null,
                addButton(n.id),
                h("button.sb-more", { type: "button", "aria-label": "More for " + n.name, onclick: (e) => { e.stopPropagation(); nodeMenu(e.currentTarget, n.id); } }, icon("dots", "xs")));
        }

        /** A filter in words. One that only leaves out what Check quality flagged is said as that: its columns
         *  ("quality_r40_edge_small is fail") say nothing to a person. */
        function said(expr) {
            const names = [];
            JSON.stringify(expr || null, (k, v) => { if (k === "obs") names.push(String(v)); return v; });
            const checks = (ws.view.notebook.cells || []).filter((c) => c.tool === "quality")
                .map((c) => ((c.run || {}).effective || {}).label).filter(Boolean);
            return names.length && names.every((x) => checks.some((l) => x === l || x.startsWith(l + "_"))) ? "Passed Check quality"
                : F().words(expr, gated());
        }

        function addButton(parent) {
            return h("button.sb-add", { type: "button", "aria-label": "Add a subset of " + (parent === ROOT ? "All cells" : (find(parent) || {}).name),
                "data-tooltip": "Add a subset (N)", onclick: (e) => { e.stopPropagation(); addChild(parent === ROOT ? null : parent); } }, icon("plus", "xs"));
        }

        let onPath = new Set(), above = null;   // the way up from the selected subset, and the box right above it
        function draw() {
            const root = d3.hierarchy(layoutData());
            d3.tree().nodeSize([COL, ROW]).separation((a, b) => (a.parent === b.parent ? 1 : 1.12))(root);
            const nodes = root.descendants();
            const pos = {};
            nodes.forEach((d) => { pos[d.data.id] = { x: d.x, y: d.y }; });
            const prev = lastPos, first = !prev[ROOT], T = dur(280);
            lastPos = pos;
            onPath = new Set(S.sel ? [ROOT, ...pathOf(S.sel).map((n) => n.id)] : []);
            above = S.sel ? (find(S.sel) || {}).parent || ROOT : null;
            world.classList.toggle("is-tracing", Boolean(S.sel));
            const from = (d) => { for (let p = d.parent; p; p = p.parent) if (prev[p.data.id]) return prev[p.data.id]; return pos[d.data.id]; };
            const into = (d) => { for (let p = d.parent; p; p = p.parent) if (pos[p.data.id]) return pos[p.data.id]; return null; };
            const sel = d3.select(world).selectAll("div.sb-node:not(.is-leaving)").data(nodes, (d) => d.data.id).join(
                (enter) => enter.append("div").each(function (d) {
                    const f = first ? pos[d.data.id] : from(d);
                    this.style.left = f.x + "px"; this.style.top = f.y + "px";
                    this._enter = true; this._delay = first ? arrive + d.depth * 45 : 0;
                }),
                (update) => update,
                (exit) => exit.each(function (d) {
                    const t = into(d); this.classList.add("is-leaving"); this.onclick = this.onpointerdown = null;
                    if (t) { this.style.left = t.x + "px"; this.style.top = t.y + "px"; }
                    setTimeout(() => this.remove(), T + 20);
                }));
            sel.each(function (d) {
                const el = this;
                el.dataset.id = d.data.id;
                el.setAttribute("role", "treeitem");
                el.setAttribute("aria-selected", (S.sel || ROOT) === d.data.id ? "true" : "false");
                nodeHTML(el, d);
                if (el._enter) {
                    el._enter = false;
                    requestAnimationFrame(() => {
                        if (!el.isConnected || !el.animate || RM.matches) return;
                        const rest = getComputedStyle(el).opacity;
                        el.animate([{ opacity: 0, transform: "scale(.94)" }, { opacity: rest, transform: "none" }],
                            { duration: 280, delay: el._delay || 0, easing: EASE_OUT, fill: "backwards" });
                    });
                }
                el.onclick = (e) => { e.stopPropagation(); if (e.target.closest("button")) return; select(d.data.id); };
                el.ondblclick = (e) => { if (d.data.id !== ROOT && !d.data.n.system && !e.target.closest("button")) rename(d.data.id); };
                el.onpointerdown = d.data.id === ROOT || d.data.n.system ? null : (e) => dragStart(e, d.data.id, el);
                el.oncontextmenu = d.data.id === ROOT ? null : (e) => { e.preventDefault(); nodeMenu(pointAt(e), d.data.id); };
            });
            void world.offsetWidth;
            sel.style("left", (d) => pos[d.data.id].x + "px").style("top", (d) => pos[d.data.id].y + "px");
            d3.select(edges).selectAll("path:not(.is-leaving)").data(root.links(), (l) => l.target.data.id).join(
                (enter) => enter.append("path").attr("d", (l) => stub(first ? pos[l.source.data.id] : from(l.target))),
                (update) => update,
                (exit) => exit.classed("is-leaving", true).transition().duration(T).style("opacity", 0)
                    .attr("d", (l) => { const t = into(l.target); return t ? stub(t) : null; }).remove())
                .attr("class", (l) => (onPath.has(l.target.data.id) ? "is-path" : ""))
                .transition().duration(T).delay((l) => (first ? arrive + l.target.depth * 45 : 0))
                .attr("d", (l) => curve(pos[l.source.data.id], pos[l.target.data.id]));
            arrive = 0;
            if (!first && S.sel && pos[S.sel]) ensureVisible(pos[S.sel]);
        }

        function pointAt(e) {
            const a = h("span.sb-point", { style: { left: e.clientX + "px", top: e.clientY + "px" } });
            document.body.append(a);
            setTimeout(() => a.remove(), 30000);
            return a;
        }

        // While the panel is open, the subset it edits stays in view beside it: its count changes with every choice.
        // The tree goes back to where it was when the panel closes, unless it was moved meanwhile.
        let aside = null;
        function clearOfPanel(id) {
            const p = lastPos[id], t = d3.zoomTransform(canvas), box = room();
            if (!p || !canvas.clientWidth) return;
            const dx = Math.max(0, box.left - t.applyX(p.x)), dy = Math.max(box.top - t.applyY(p.y), Math.min(0, box.bottom - t.applyY(p.y + NODE_H)));
            if (!dx && dy >= 0) return;
            if (!aside) aside = { from: t };
            aside.to = t.translate(dx / t.k, Math.min(0, dy) / t.k);
            canvasSel.transition().duration(dur(320)).call(zoom.transform, aside.to);
        }
        function backFromPanel() {
            const was = aside, t = d3.zoomTransform(canvas);
            aside = null;
            if (was && !S.closed && Math.abs(t.k - was.to.k) < 0.001 && Math.abs(t.x - was.to.x) < 1 && Math.abs(t.y - was.to.y) < 1) {
                canvasSel.transition().duration(dur(320)).call(zoom.transform, was.from);
            }
        }

        function room() {
            const r = map ? map.insets() : { right: 0, bottom: 0 };
            const panel = S.browser && S.browser.el && S.browser.el.isConnected ? S.browser.el : null;
            const over = panel ? panel.offsetLeft + panel.offsetWidth - stage.offsetLeft : 0;
            // Beside the map where a box fits there, otherwise above it (the panel open leaves no room beside).
            const above = r.right > canvas.clientWidth / 2 || canvas.clientWidth - 48 - Math.max(0, over) - r.right < NODE_W;
            return { left: Math.max(0, over) + 24, top: 24, right: canvas.clientWidth - 24 - (above ? 0 : r.right),
                bottom: canvas.clientHeight - 24 - (above ? r.bottom : 0) };
        }

        function ensureVisible(p) {
            if (!canvas.clientWidth) return;
            if (S.browser && S.browser.el && S.browser.el.isConnected) { clearOfPanel(S.sel); return; }
            const t = d3.zoomTransform(canvas), box = room();
            const x0 = t.applyX(p.x), x1 = t.applyX(p.x + NODE_W), y0 = t.applyY(p.y), y1 = t.applyY(p.y + NODE_H);
            let dx = 0, dy = 0;
            if (x0 < box.left) dx = box.left - x0; else if (x1 > box.right) dx = box.right - x1;
            if (y1 > box.bottom) dy = box.bottom - y1;
            if (y0 + dy < box.top) dy = box.top - y0;
            if (dx || dy) canvasSel.transition().duration(dur(320)).call(zoom.translateBy, dx / t.k, dy / t.k);
        }

        function fit(animate) {
            const b = Object.values(lastPos);
            if (!b.length || !canvas.clientWidth) return;
            const x0 = Math.min(...b.map((p) => p.x)), x1 = Math.max(...b.map((p) => p.x)) + NODE_W;
            const y0 = Math.min(...b.map((p) => p.y)), y1 = Math.max(...b.map((p) => p.y)) + NODE_H;
            const box = room();
            const W = box.right - box.left, H = canvas.clientHeight - 48;
            const k = Math.max(0.25, Math.min(1.05, (W - 40) / (x1 - x0), (H - 40) / (y1 - y0)));
            const t = d3.zoomIdentity.translate(box.left + (W - (x1 - x0) * k) / 2 - x0 * k, 40 + Math.max(0, (H - 40 - (y1 - y0) * k) / 3) - y0 * k).scale(k);
            (animate ? canvasSel.transition().duration(dur(360)) : canvasSel).call(zoom.transform, t);
        }
        function zoomBy(f) { canvasSel.transition().duration(dur(200)).call(zoom.scaleBy, f); }

        // -- drag a node onto another to take it from there ------------------------------------

        function dragStart(e, id, el) {
            if (e.button !== 0 || e.target.closest("button")) return;
            const sx = e.clientX, sy = e.clientY;
            let on = false, over = null, ghost = null;
            const clear = () => world.querySelectorAll(".sb-node.is-drop").forEach((x) => x.classList.remove("is-drop"));
            const mv = (ev) => {
                if (!on) {
                    if (Math.hypot(ev.clientX - sx, ev.clientY - sy) < 5) return;
                    on = true; dragging = true; UI().close(); el.classList.add("is-dragging"); document.body.style.cursor = "grabbing";
                    ghost = h("div.sb-ghost", null, h("span", null, find(id).name), h("span.sb-ghost-to"));
                    document.body.append(ghost);
                }
                ghost.style.transform = `translate(${ev.clientX + 14}px, ${ev.clientY + 12}px)`;
                const hit = document.elementFromPoint(ev.clientX, ev.clientY);
                const nd = hit && hit.closest(".sb-world .sb-node:not(.is-leaving)");
                const t = nd ? nd.dataset.id : null;
                const ok = t && t !== id && (t === ROOT || !isUnder(t, id)) && t !== (find(id).parent || ROOT) ? t : null;
                if (ok !== over) {
                    clear(); if (ok) nd.classList.add("is-drop"); over = ok;
                    ghost.querySelector(".sb-ghost-to").textContent = ok ? "→ from " + (ok === ROOT ? "All cells" : find(ok).name) + ": its cells change" : "";
                }
            };
            const end = (cancel) => {
                document.removeEventListener("pointermove", mv); document.removeEventListener("pointerup", up); document.removeEventListener("keydown", kd, true);
                if (!on) return;
                ghost.remove(); clear(); el.classList.remove("is-dragging"); document.body.style.cursor = "";
                setTimeout(() => { dragging = false; }, 0);
                const swallow = (x) => { x.stopPropagation(); x.preventDefault(); };
                document.addEventListener("click", swallow, true); setTimeout(() => document.removeEventListener("click", swallow, true), 0);
                if (cancel || !over) return;
                const to = over;
                guard(id, () => {
                    change(() => { find(id).parent = to === ROOT ? null : to; });
                    const node = find(id);
                    ws.toast(node.name + " is now taken from " + (node.parent ? find(node.parent).name : "All cells") + ".");
                });
            };
            const up = () => end(false);
            const kd = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(true); } };
            document.addEventListener("pointermove", mv); document.addEventListener("pointerup", up); document.addEventListener("keydown", kd, true);
        }

        // -- changes, undo, saving ------------------------------------------------------------------

        const snapshot = () => JSON.stringify({ nodes: S.nodes, sel: S.sel });
        function restore(text) {
            // The panel edits the subset as it was: it closes, and opens again on the restored one.
            if (S.browser) S.browser.close();
            const s = JSON.parse(text);
            S.nodes = s.nodes; S.sel = s.sel && find(s.sel) ? s.sel : null;
            afterChange(true);
        }
        function change(fn, keepEditor) {
            S.undo.push(snapshot());
            if (S.undo.length > 200) S.undo.shift();
            S.redo = [];
            fn();
            afterChange(!keepEditor);
        }
        function afterChange(repaintCard) {
            draw();
            // The panel's header names the subset it edits: a rename on the card or in the tree reaches it.
            const open = S.browser && S.sel ? find(S.sel) : null;
            if (open && S.browser.setTitle) S.browser.setTitle(open.name);
            if (repaintCard) paintCard();
            paintHead();
            evaluateSoon();
            persistSoon();
        }
        // The panel hands over its markers as it closes: closed first, that change is the one undone.
        function undo() { if (S.browser) S.browser.close(); if (!S.undo.length) return; window.PlexoraTelemetry?.friction("notebook.subset.create", "undo"); S.redo.push(snapshot()); restore(S.undo.pop()); }
        function redo() { if (S.browser) S.browser.close(); if (!S.redo.length) return; S.undo.push(snapshot()); restore(S.redo.pop()); }

        let saveTimer = 0, saveRun = Promise.resolve();
        function persistSoon() { clearTimeout(saveTimer); saving.textContent = "Saving…"; saveTimer = setTimeout(persist, 600); }
        function persist() {
            clearTimeout(saveTimer);
            const nodes = S.nodes.map(wire);
            saveRun = saveRun.then(async () => {
                const named = () => JSON.stringify(((ws.view || {}).data || []).map((d) => d.name)), before = named();
                const answer = await ws.op({ op: "set_subsets", nodes }, { quiet: true });
                // The data in use is named in the top bar, which stays in view over the sheet: a rename reaches it.
                if (answer && ws.paintHeader && named() !== before) ws.paintHeader();
                if (S.closed && !answer) return;
                if (!answer) {
                    // Refused (a built subset that steps work on): the notebook's tree as it is.
                    S.nodes = ((ws.view.subsets || {}).nodes || []).map((n) => Object.assign(wire(n), { cell: n.cell || null }));
                    if (S.sel && !find(S.sel)) S.sel = null;
                    draw(); paintCard(); evaluateSoon();
                    saving.textContent = "";
                    return;
                }
                const fresh = (answer.view.subsets || {}).nodes || [];
                S.nodes.forEach((n) => { const f = fresh.find((x) => x.id === n.id); n.cell = f ? f.cell || null : null; });
                saving.textContent = "Saved";
                setTimeout(() => { if (saving.textContent === "Saved") saving.textContent = ""; }, 1400);
                draw(); paintCard(false);
            });
            return saveRun;
        }
        function flush() { if (saveTimer) persist(); return saveRun; }

        // -- counting -----------------------------------------------------------------------------

        let evalTimer = 0;
        function evaluateSoon() { clearTimeout(evalTimer); evalTimer = setTimeout(evaluate, 160); }
        async function evaluate() {
            const seq = ++S.seq;
            const parent = S.sel ? (find(S.sel) || {}).parent || null : null;
            const shown = S.sel || startParent();   // with nothing chosen, the box the card describes
            const asked = [];
            const describe = asked.slice(0, 8).map((v) => Object.assign({ node: parent, bins: 40 },
                v.obs ? { obs: v.obs } : { marker: v.marker, layer: v.layer || null }));
            try {
                const url = window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/evaluate");
                const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ nodes: S.nodes.map(wire), selected: shown, describe }) });
                if (!response.ok) {
                    let said = null;
                    try { said = await response.json(); } catch (err) { said = null; }
                    throw new Error((said && said.message) || "The subsets could not be counted.");
                }
                const { meta, arrays } = window.ScimapEmbed.unpack(await response.arrayBuffer());
                if (seq !== S.seq || S.closed) return;
                S.error = "";
                S.counts = { total: meta.total, nodes: meta.nodes || {} };
                const next = new Map();
                asked.slice(0, 8).forEach((v, i) => { const s = (meta.describe || [])[i]; if (s) next.set(v.key, s); });
                S.summaries = next;
                if (map) map.setMask(shown ? (arrays.mask || new Uint8Array(0)) : null, meta.total, meta.fullest);
            } catch (err) {
                if (seq !== S.seq || S.closed) return;
                S.error = err.message;
            }
            draw();
            paintResult();
            if (S.browser && S.sel) S.browser.setCount(countLine(S.sel));
            paintHead();
        }

        // -- what a node's filter can read -----------------------------------------------------------

        function baseOf(id) {
            const chain = pathOf(id).slice(0, -1).reverse();
            for (const n of chain) { const f = facts(n.id); if (f.dataId && f.status !== "lazy") return f.dataId; }
            return "main";
        }
        function gated() { const f = S.fields.get(baseOf(S.sel)) || S.fields.get("main"); return (f && f.gated) || "gated"; }
        async function loadFields(base) {
            if (S.fields.has(base)) return S.fields.get(base);
            let answer = null;
            try {
                const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId)
                    + "/subsets/fields?data=" + encodeURIComponent(base)));
                answer = await response.json();
            } catch (err) { answer = null; }
            const fields = answer && answer.fields ? answer.fields : { columns: [], markers: [], layers: [] };
            S.fields.set(base, fields);
            return fields;
        }

        // -- the card on the left: the selected node ---------------------------------------------------

        let editor = null, resultNode = null, editorFor = null;
        function paintCard(full = true) {
            if (!full && editorFor === S.sel) { paintResult(); paintCardHead(); return; }
            card.textContent = "";
            editor = null; resultNode = null; editorFor = S.sel;
            if (!S.sel) { paintRootCard(); return; }
            const n = find(S.sel);
            if (!n) { S.sel = null; paintRootCard(); return; }
            const parent = n.parent ? find(n.parent) : null;
            const headBox = h("div.sb-card-head");
            card.append(headBox);
            paintCardHead(headBox);
            card.append(h("button.sb-from", { type: "button", onclick: () => select(n.parent || ROOT) },
                h("span.sb-from-label", null, "From"), h("span.sb-from-name", null, parent ? parent.name : "All cells"),
                h("span.sb-from-count", null, fmt(parent ? (S.counts.nodes[parent.id] || {}).kept : S.counts.total) + " cells")));
            const filterBox = h("div.sb-filter");
            if (n.system) {
                filterBox.append(h("p.sb-note", null, "Made by Prepare: every cell except those with unmeasured values. It cannot be edited; add subsets beneath it."));
                card.append(filterBox);
            } else {
                const summary = readOnly(n);
                summary.classList.add("is-link");
                summary.addEventListener("click", () => editNode(n.id, "cells"));
                card.append(section("Cells", "adata.obs", () => editNode(n.id, "cells")), summary);
            }
            if (!n.system) {
                const markers = markersSection(n);
                card.append(markers);
                // Its count needs the base's markers, read once.
                if (!S.fields.has(baseOf(n.id))) loadFields(baseOf(n.id)).then(() => {
                    if (editorFor === n.id && markers.isConnected) markers.replaceWith(markersSection(n));
                });
            }
            resultNode = h("div.sb-result");
            card.append(resultNode);
            paintResult();
            card.append(h("div.sb-card-foot", null,
                inUse(n.id) ? h("button.sb-btn.sb-use.is-inuse", { type: "button", disabled: true }, icon("check", "xs"), h("span", null, "In use for analysis"))
                    : h("button.sb-btn.is-primary.sb-use", { type: "button", onclick: () => use(n.id) }, icon("play", "xs"), h("span", null, "Use for analysis")),
                h("button.sb-btn.sb-save", { type: "button", disabled: n.system ? true : null, onclick: () => saveNode(n.id) }, icon("save", "xs"), h("span", null, "Save…"))));
        }

        // -- used subsets: a warning before their cells change ------------------------------------------

        /** The steps working on a subset or on any subset below it (editing it changes their cells). */
        function usedBelow(id) {
            const list = [find(id), ...descendants(id)].filter(Boolean);
            const used = list.filter((x) => facts(x.id).users);
            return { users: used.reduce((a, x) => a + facts(x.id).users, 0), nodes: used };
        }
        function locked(id) { return Boolean(id && usedBelow(id).users && !S.unlocked.has(id)); }
        function guard(id, run) { if (!locked(id)) { run(); return; } askEdit(id, run); }

        function askEdit(id, run) {
            const n = find(id);
            const { users, nodes } = usedBelow(id);
            const below = nodes.filter((x) => x.id !== id);
            const scrim = h("div.sb-confirm-scrim");
            const ok = h("button.sb-btn.is-primary", { type: "button" }, "Edit anyway");
            const no = h("button.sb-btn", { type: "button" }, "Only look");
            const box = h("div.sb-confirm", { role: "alertdialog", "aria-modal": "true", "aria-label": n.name + " is used in analysis" },
                h("div.sb-confirm-icon", null, icon("warning", "sm")),
                h("div.sb-confirm-text", null,
                    h("strong", null, n.name + " is used in analysis"),
                    h("p", null, users + " step" + (users === 1 ? " works" : "s work") + " on " + (below.length && !nodes.some((x) => x.id === id)
                        ? "subsets below it (" + below.map((x) => x.name).join(", ") + ")"
                        : n.name + (below.length ? " and the subsets below it" : "")) + ". "
                        + "Changing what it keeps puts " + (users === 1 ? "that step" : "them") + " out of date: "
                        + (users === 1 ? "it runs" : "they run") + " again on the new cells."),
                    h("div.sb-confirm-actions", null, no, ok)));
            body.append(scrim, box);
            requestAnimationFrame(() => ok.focus());
            const finish = (edit) => {
                S.confirm = null; scrim.remove(); box.remove();
                if (!edit) { paintCard(); return; }
                S.unlocked.add(id);
                if (run) run(); else paintCard();
            };
            S.confirm = { cancel: () => finish(false) };
            ok.onclick = () => finish(true);
            no.onclick = () => finish(false);
            scrim.onclick = () => finish(false);
        }

        function readOnly(n) {
            const e = F().asExpression(n.expr);
            const parts = !e ? [] : Object.keys(e).length === 1 && Array.isArray(e.all) ? e.all : [e];
            const join = e && Object.keys(e).length === 1 && Array.isArray(e.any) ? "or" : "and";
            const list = e && join === "or" ? e.any : parts;
            const box = h("div.sb-readonly");
            if (!list.length) box.append(h("div.sb-ro-row.is-muted", null, "Every cell of its parent"));
            list.forEach((x, i) => {
                if (i) box.append(h("div.sb-join", null, join));
                const plain = said(x), full = F().words(x, gated());
                box.append(h("div.sb-ro-row", { "data-tooltip": plain === full ? null : full }, plain));
            });
            return box;
        }

        // -- the markers a subset keeps ---------------------------------------------------------------

        /** The markers a node keeps: those every node on its path keeps (null: all). The server's markers_of. */
        function keptOf(id) {
            if (!id) return null;
            let kept = null;
            pathOf(id).forEach((x) => {
                if (!Array.isArray(x.markers)) return;
                kept = kept === null ? x.markers.slice() : kept.filter((m) => x.markers.includes(m));
            });
            return kept;
        }

        /** The fields a node's filter reads: its base's, markers limited to those its parent keeps. */
        function fieldsFor(id) {
            const base = S.fields.get(baseOf(id)) || S.fields.get("main") || { columns: [], markers: [], layers: [] };
            const parent = id ? (find(id) || {}).parent : null;
            const kept = keptOf(parent);
            if (!kept) return base;
            return Object.assign({}, base, { markers: (base.markers || []).filter((m) => kept.includes(m)) });
        }

        /** A numbered part of the card: "1 Cells · adata.obs", what it does beneath. */
        function part(number, name, slot, say) {
            return h("div.sb-part", null, h("span.sb-part-n", null, String(number)),
                h("div.sb-part-text", null, h("strong", null, name, h("span", null, slot)), h("span", null, say)));
        }

        /** A part's heading in the card: its name, where it lives in the AnnData, and Edit. */
        function section(name, slot, onEdit) {
            return h("div.sb-sec", null, h("span.sb-sec-name", null, name), h("span.sb-sec-slot", null, slot), h("span.sb-grow"),
                h("button.sb-link.sb-sec-edit", { type: "button", onclick: onEdit }, icon("rename", "xs"), h("span", null, "Edit")));
        }

        function markersSection(n) {
            const parent = n.parent ? find(n.parent) : null;
            const offered = fieldsFor(n.id).markers || [];
            const mine = keptOf(n.id);
            const own = Array.isArray(n.markers);
            let text;
            if (!mine) text = offered.length ? "All " + offered.length + " " + feature() + "s" : "All " + feature() + "s";
            else if (!own) text = mine.length + " " + feature() + "s, as " + (parent ? parent.name : "its parent") + " keeps";
            else text = mine.length + " of " + offered.length + ": " + mine.slice(0, 6).join(", ") + (mine.length > 6 ? ", …" : "");
            return h("div.sb-markers", null,
                section(feature() === "gene" ? "Genes" : "Markers", "adata.var", () => editNode(n.id, "markers")),
                h("div.sb-markers-row", { onclick: (e) => { if (!e.target.closest("button")) editNode(n.id, "markers"); } },
                    h("span.sb-markers-text", null, text),
                    own ? h("button.sb-link", { type: "button", onclick: () => guard(n.id, () => change(() => { delete find(n.id).markers; })) }, "Keep all") : null));
        }

        /** The panel the sheet reopens on its own (a reload, a step card) gives way to anything the user does first. */
        function cancelReopen() { clearTimeout(reopen); reopen = 0; }

        /** Edit a subset in the panel: its cells and its markers. A subset steps work on asks first. */
        function editNode(id, tabName, add) {
            const n = find(id);
            if (!n || n.system) return;
            cancelReopen();
            guard(id, () => openPanel(id, tabName, add));
        }

        // One panel at a time: each open is numbered and only the latest one asked for opens (its fields may
        // load after a later open's). `asked` is that latest open; a panel it replaces on the same subset hands
        // its part over (a subset made here is still dropped if left empty, still used once it has a filter).
        let panelSeq = 0, asked = null;
        function openPanel(id, tabName, add) {
            cancelReopen();
            if (asked && asked.id === id && asked.add) add = true;
            const seq = ++panelSeq;
            asked = { seq, id, add };
            if (S.browser) S.browser.close();
            const n = find(id);
            const parent = n.parent ? find(n.parent) : null;
            const group = F().fromExpr(n.expr);
            loadFields(baseOf(id)).then(() => {
                if (S.closed || S.sel !== id || seq !== panelSeq) return;
                if (S.browser) S.browser.close();
                const fields = fieldsFor(id);
                const browser = S.browser = window.ScimapSubsetBrowser.open(body, {
                    title: (find(id) || n).name, parentName: parent ? parent.name : "All cells", fields, gated: gated(), feature: feature(), tab: tabName, add: add || !n.expr,
                    filter: { group, onChange: (g) => { const expr = F().toExpr(g); change(() => { const x = find(id), was = x.expr; x.expr = expr; renameByFilter(x, was); }); } },
                    markers: { selected: keptOf(id) || fields.markers,
                        onChange: (list) => change(() => { const x = find(id); if (!list) delete x.markers; else x.markers = list; }) },
                    labeled: labeledElsewhere(id),
                    profile: async (variables, extra) => {
                        const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/profile"), {
                            method: "POST", headers: { "Content-Type": "application/json" },
                            body: JSON.stringify(Object.assign({ nodes: S.nodes.map(wire), node: n.parent || null, variables, bins: 16 }, extra || {})) });
                        const answer = await response.json();
                        return answer.profiles || [];
                    },
                    preview: (alone, combined) => previewCounts(n, alone, combined),
                    drawOnMap: (row, after) => drawShape(row, after),
                    onTab: (t) => remember(t),
                    onClose: () => {
                        // It closes after its fade: a panel opened meanwhile stays the sheet's.
                        if (S.browser === browser) S.browser = null;
                        if (!S.browser) backFromPanel();
                        const latest = seq === panelSeq;
                        if (latest) asked = null;
                        // Replaced by a panel on the same subset: that one carries on.
                        if (!latest && asked && asked.id === id) return;
                        // A subset made here and left with nothing of its own is not made at all.
                        const x = find(id);
                        if (add && x && !x.expr && !Array.isArray(x.markers) && !S.closed) discard(id);
                        // One made and given a filter is used for analysis as it is made: no second confirmation.
                        else if (add && x && x.expr && !x.cell) use(id, { stay: true });
                        if (!S.closed && latest) remember(null);
                    },
                });
                S.browser.setCount(countLine(id));
                clearOfPanel(id);
                remember(tabName || "cells");
            });
        }

        /** Note what is open now, for a reload. */
        function remember(panelTab) { if (!S.closed) keep(nbId, { sel: S.sel, panel: panelTab === undefined ? (S.browser ? "cells" : null) : panelTab }); }

        /** Drop a subset made and left empty, with the undo step that made it. */
        function discard(id) {
            const x = find(id);
            if (!x) return;
            S.nodes = S.nodes.filter((n) => n.id !== id);
            if (S.undo.length) {
                const last = JSON.parse(S.undo[S.undo.length - 1]);
                if (!(last.nodes || []).some((n) => n.id === id)) S.undo.pop();
            }
            if (S.sel === id) S.sel = x.parent || null;
            draw(); paintCard(); paintHead(); evaluateSoon(); persistSoon();
        }

        function countLine(id) {
            const c = S.counts.nodes[id] || {};
            const n = find(id);
            const parent = n && n.parent ? find(n.parent) : null;
            return c.kept === undefined || c.kept === null ? "" : fmt(c.kept) + " cells · " + pct(c.share) + " of " + (parent ? parent.name : "All cells");
        }

        /** How many cells a condition keeps on its own, and with the subset's others, within the parent. */
        async function previewCounts(n, alone, combined) {
            const extra = [{ id: "__alone", parent: n.parent || null, name: "", expr: alone },
                { id: "__with", parent: n.parent || null, name: "", expr: combined }];
            const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/evaluate"), {
                method: "POST", headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ nodes: [...S.nodes.map(wire), ...extra] }) });
            if (!response.ok) throw new Error("not counted");
            const { meta } = window.ScimapEmbed.unpack(await response.arrayBuffer());
            const a = meta.nodes.__alone || {}, b = meta.nodes.__with || {};
            return { alone: a.kept || 0, combined: b.kept || 0, of: a.ofParent || 0 };
        }

        function paintCardHead(box) {
            const target = box || card.querySelector(".sb-card-head");
            if (!target || !S.sel) return;
            const n = find(S.sel);
            if (!n) return;
            const f = facts(n.id);
            const [word, tip] = STATUS[f.status] || STATUS.lazy;
            target.textContent = "";
            const name = h("input.sb-card-name", { type: "text", value: n.name, maxlength: "60", spellcheck: "false", "aria-label": "Subset name",
                readonly: n.system ? true : null,
                onchange: () => { const v = name.value.trim().replace(/\s+/g, " ").slice(0, 60); if (v && v !== n.name) change(() => { n.name = v; }, true); else name.value = n.name; },
                onkeydown: (e) => { if (e.key === "Enter") name.blur(); if (e.key === "Escape") { name.value = n.name; name.blur(); e.stopPropagation(); } } });
            target.append(name, h("span.sb-status.sb-st-" + f.status, { "data-tooltip": tip }, h("i"), word),
                h("button.sb-icon", { type: "button", "aria-label": "More", onclick: (e) => nodeMenu(e.currentTarget, n.id) }, icon("dots", "xs")));
        }

        /** The cells of what a new subset starts from while none is chosen: the data in use, or All cells. */
        const startCount = () => { const base = startParent(); return base ? (S.counts.nodes[base] || {}).kept : S.counts.total; };

        /** Nothing chosen: what a new subset starts from (startParent), its cells, and the subsets under it. */
        function paintRootCard() {
            const base = startParent(), name = base ? find(base).name : "All cells";
            const images = (ws.view.working || {}).images || [];
            const top = childrenOf(base || ROOT);
            card.append(
                h("div.sb-card-head", null, h("div.sb-card-title", null, name)),
                h("p.sb-root-count", null, h("b.sb-root-n", null, fmt(startCount())), " cells", !base && images.length > 1 ? " in " + images.length + " images" : ""),
                h("p.sb-note", null, "A subset keeps the cells of the one above it that meet its filter: on any column, a " + feature() + "'s expression, a gate or a shape on the map. "
                    + "It is a definition until you use it for analysis; then it is built once."),
                h("button.sb-btn.is-primary.sb-add-first", { type: "button", onclick: () => addChild(base) }, icon("plus", "xs"),
                    h("span", null, "Add a subset of " + name)));
            if (top.length) {
                card.append(h("div.sb-section-label", null, "Subsets"));
                const list = h("div.sb-quick");
                top.forEach((n) => {
                    const c = S.counts.nodes[n.id] || {};
                    list.append(h("button.sb-quick-row", { type: "button", "data-id": n.id, onclick: () => select(n.id) },
                        h("span.sb-quick-name", null, n.name), h("span.sb-quick-count", null, fmt(c.kept))));
                });
                card.append(list);
            }
            resultNode = null;
        }

        function paintResult() {
            if (!S.sel) {
                // All cells: its own count and those of the subsets listed, as they are counted.
                const total = card.querySelector(".sb-root-n");
                if (total) total.textContent = fmt(startCount());
                card.querySelectorAll(".sb-quick-row").forEach((row) => {
                    row.querySelector(".sb-quick-count").textContent = fmt((S.counts.nodes[row.dataset.id] || {}).kept);
                });
                return;
            }
            if (!resultNode) return;
            const n = find(S.sel);
            const from = card.querySelector(".sb-from-count");
            if (from && n) {
                const p = n.parent ? find(n.parent) : null;
                from.textContent = fmt(p ? (S.counts.nodes[p.id] || {}).kept : S.counts.total) + " cells";
            }
            const c = S.counts.nodes[S.sel] || {};
            resultNode.textContent = "";
            if (S.error) { resultNode.append(h("p.sb-error", null, S.error)); return; }
            if (c.error) { resultNode.append(h("p.sb-error", null, c.error)); return; }
            const parent = n && n.parent ? find(n.parent) : null;
            put(resultNode,
                typeof c.kept === "number" ? null : h("p.sb-counting", null, "Counting the cells…"),
                typeof c.kept !== "number" ? null : h("div.sb-result-big", null, h("b", null, fmt(c.kept)), h("span", null, " cells")),
                c.kept === 0 ? h("div.sb-result-sub", null, "No cell meets this filter. Change a condition or take one out.") : null,
                typeof c.kept !== "number" || c.kept === 0 ? null : h("div.sb-result-sub", null, pct(c.share) + " of " + (parent ? parent.name : "All cells")
                    + (parent && S.counts.total && typeof c.kept === "number" ? " · " + pct(c.kept / S.counts.total) + " of all cells" : "")));
        }

        function paintHead() {
            undoBtn.disabled = !S.undo.length;
            redoBtn.disabled = !S.redo.length;
            const count = S.nodes.filter((n) => !n.system).length;
            title.setSub(count ? count + " subset" + (count === 1 ? "" : "s") : "");
        }

        // -- actions ---------------------------------------------------------------------------------

        function select(id) {
            // All cells clicked on is a choice: the next subset goes under it. With nothing chosen it goes under the data in use.
            const root = id === ROOT, was = S.onRoot;
            if (root) id = null;
            S.onRoot = root;
            if (S.sel === id) { if (id === null && was !== root) { draw(); paintCard(); evaluateSoon(); } return; }
            cancelReopen();
            S.sel = id;
            try { localStorage.setItem(LAST_NODE + nbId, id || ""); } catch (_) { /* private mode */ }
            draw();
            paintCard();
            evaluateSoon();
            // Selecting opens it for editing in the panel; one that steps work on is only shown (Edit asks first).
            if (S.browser) S.browser.close();
            remember(null);
            if (id && !(find(id) || {}).system && !locked(id)) editNode(id, "cells");
        }

        /** Where a new subset goes when none is chosen: under the data in use, which holds what the steps so far
         *  made (its cell types); else under Measured cells when Prepare left cells out. */
        function startParent() {
            if (S.onRoot) return null;
            const v = S.nodes.find((x) => inUse(x.id)) || S.nodes.find((x) => x.system);
            return v ? v.id : null;
        }

        /** The subsets whose cells carry labels (cell types, clusters) that the data this one reads does not. */
        function labeledElsewhere(id) {
            const here = baseOf(id);
            const makers = ((ws.view.notebook || {}).cells || []).filter((c) => ["celltypes", "cluster"].includes(c.tool) && c.run);
            const on = new Set(makers.map((c) => c.data_id || "main").filter((d) => d !== here));
            return S.nodes.filter((n) => on.has(facts(n.id).dataId)).map((n) => n.name);
        }

        function nameFor(parent) {
            const taken = new Set(S.nodes.map((n) => n.name));
            for (let i = S.nodes.length + 1; ; i += 1) { const name = "Subset " + i; if (!taken.has(name)) return name; }
        }

        /** The name a filter gives: "Tumor" for ROI is Tumor, else its words where they are short. Null: none. */
        function nameOf(expr, id) {
            const e = expr && Array.isArray(expr.all) && expr.all.length === 1 ? expr.all[0] : expr;
            if (!e || typeof e !== "object") return null;
            const one = e.obs && Array.isArray(e.in) ? (e.in.length <= 2 ? e.in.join(" + ") : e.in.join(", ").length <= 32 ? e.in.join(", ") : e.in[0] + " + " + (e.in.length - 1) + " more") : null;
            const name = one || F().words(expr, gated()).replace(/ \(log\)/g, "");   // the scale markers are read on
            return name && name.length <= 32 && !S.nodes.some((n) => n.id !== id && n.name === name) ? name : null;
        }

        /** A subset nobody named follows its filter: "Subset 3" said nothing in the step list and the data picker. */
        function renameByFilter(n, before) {
            if (!/^Subset \d+$/.test(n.name) && n.name !== nameOf(before, n.id)) return;
            n.name = nameOf(n.expr, n.id) || (/^Subset \d+$/.test(n.name) ? n.name : nameFor(n.parent));
        }

        /** `start`: `{column, value}`, the condition it opens with (an ROI's "Keep the cells of one ROI"). */
        function addChild(parent, start) {
            const node = { id: newId(), parent: parent || null, name: start && start.value && !S.nodes.some((n) => n.name === start.value) ? start.value : nameFor(parent),
                expr: start && start.value ? { obs: start.column, in: [start.value] } : null, cell: null };
            if (parent) S.collapsed.delete(parent);
            change(() => { S.nodes.push(node); S.sel = node.id; });
            openPanel(node.id, "cells", !node.expr);
        }

        function duplicate(id) {
            const n = find(id);
            const copy = { id: newId(), parent: n.parent, name: (n.name + " copy").slice(0, 60), expr: n.expr ? JSON.parse(JSON.stringify(n.expr)) : null, cell: null };
            change(() => { S.nodes.splice(S.nodes.indexOf(n) + 1, 0, copy); S.sel = copy.id; });
        }

        function remove(id, keepChildren) {
            const n = find(id);
            const gone = keepChildren ? [n] : [n, ...descendants(id)];
            const busy = gone.filter((x) => facts(x.id).users);
            if (busy.length) {
                const users = busy.reduce((a, x) => a + facts(x.id).users, 0);
                ws.toast(users + " step" + (users === 1 ? "" : "s") + " work on " + busy[0].name + "; switch " + (users === 1 ? "it" : "them") + " to other data first.");
                return;
            }
            change(() => {
                if (keepChildren) S.nodes.forEach((x) => { if (x.parent === id) x.parent = n.parent; });
                const ids = new Set(gone.map((x) => x.id));
                S.nodes = S.nodes.filter((x) => !ids.has(x.id));
                if (S.sel && ids.has(S.sel)) S.sel = n.parent || null;
            });
        }

        function askRemove(anchor, id) {
            const n = find(id);
            const kids = descendants(id).length;
            if (!kids) { remove(id, false); return; }
            floatMenu(anchor, [
                { label: "Delete " + n.name + " and its " + kids + " subset" + (kids === 1 ? "" : "s"), icon: "trash", danger: true, onSelect: () => remove(id, false) },
                { label: "Delete " + n.name + " only; its subsets move up", icon: "up", onSelect: () => remove(id, true) }]);
        }

        function rename(id) {
            const el = world.querySelector(`.sb-node[data-id="${CSS.escape(id)}"] .sb-name`);
            const n = find(id);
            if (!el || !n) return;
            const input = h("input.sb-rename", { type: "text", value: n.name, maxlength: "60", spellcheck: "false", "aria-label": "Subset name" });
            el.replaceWith(input);
            input.focus(); input.select();
            let over = false;
            const finish = (keep) => {
                if (over) return; over = true; renaming = null;
                const v = input.value.trim().replace(/\s+/g, " ").slice(0, 60);
                if (keep && v && v !== n.name) change(() => { n.name = v; }); else draw();
            };
            renaming = { cancel: () => finish(false) };
            input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
            input.addEventListener("blur", () => finish(true));
            input.addEventListener("pointerdown", (e) => e.stopPropagation());
        }

        function floatMenu(anchor, items) {
            const node = h("div.sb-menu", { role: "menu" });
            items.forEach((it) => {
                if (it.sep) { node.append(h("div.sb-menu-sep")); return; }
                node.append(h("button.sb-menu-item" + (it.danger ? ".is-danger" : ""), { type: "button", role: "menuitem", disabled: it.disabled ? true : null,
                    onclick: () => { UI().close(); it.onSelect(); } }, icon(it.icon || "dots", "xs"), h("span", null, it.label),
                it.hint ? h("span.sb-menu-hint", null, it.hint) : null));
            });
            UI().float(anchor, node, { width: 280 });
        }

        function nodeMenu(anchor, id) {
            const n = find(id);
            if (!n) return;
            const f = facts(id);
            floatMenu(anchor, [
                n.system ? null : { label: "Rename", icon: "rename", hint: "↵", onSelect: () => rename(id) },
                { label: "Add a subset of it", icon: "plus", hint: "N", onSelect: () => addChild(id) },
                n.system ? null : { label: "Duplicate", icon: "copy", onSelect: () => duplicate(id) },
                { sep: true },
                { label: f.status === "lazy" ? "Use for analysis" : "Use for analysis again", icon: "play", onSelect: () => use(id) },
                { label: "Save…", icon: "save", disabled: n.system, onSelect: () => saveNode(id) },
                n.system ? null : { sep: true },
                n.system ? null : { label: "Delete…", icon: "trash", danger: true, hint: "⌫", onSelect: () => askRemove(anchor, id) },
            ].filter(Boolean));
        }

        /** POST subsets/use: `{view, cell?, data_id?, job_id?}`. */
        async function postUse(id, steps) {
            const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/use"),
                { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(steps ? { node: id, steps } : { node: id }) });
            const body = await response.json();
            if (!response.ok || body.success === false) throw new Error(body.message || "It could not be used.");
            return body;
        }

        /** The steps that worked on the data in use until now and can follow the subset: those with a result,
         *  that make no data themselves and made nothing the subset's own filter reads. */
        function followers(id, before) {
            const view = ws.view || {};
            const makers = new Set((view.data || []).map((d) => d.cell_id).filter(Boolean));
            const reads = JSON.stringify(pathOf(id).map((x) => x.expr || null));
            return ((view.notebook || {}).cells || []).filter((c) => (c.data_id || "main") === before
                && !["prepare", "subset", "regions"].includes(c.tool) && !makers.has(c.id) && c.run
                && !(((c.run.effective || {}).label) && reads.includes(JSON.stringify(String(c.run.effective.label)))));
        }

        /** Use a subset for analysis: it is the data in use at once (the top bar, new steps, the guided
         *  analysis), and is made if it is not yet. `o.stay` keeps the sheet open (a subset just made
         *  is used as it is made, owner 2026-12-17). Steps already run keep their cells; the note offers
         *  to move them. */
        async function use(id, o) {
            const opts = o || {};
            const n = find(id);
            if (!n) return;
            if (!n.system && !n.expr && !pathOf(id).some((x) => x.expr)) {
                if (!opts.stay) ws.toast(n.name + " keeps every cell: give it a filter first.");
                return;
            }
            await flush();
            // A subset of no cells would only make a step that fails.
            const none = () => (S.counts.nodes[id] || {}).kept === 0;
            if (none()) await evaluate();
            if (none()) {
                if (!opts.stay) ws.toast("No cell meets the filter of " + n.name + ": change it first.");
                return;
            }
            const before = ws.dataCurrent || (ws.view.notebook || {}).data_current || "main";
            try {
                const body = await postUse(id);
                const target = body.data_id || (body.cell ? "d_" + body.cell : null);
                ws.quietDataSwitch = target;
                ws.apply(body.view);
                // The top bar names the data in use: the step that makes it, else no step.
                if (typeof ws.select === "function") ws.select(body.cell || null);
                S.nodes.forEach((x) => { const f = (body.view.subsets.nodes || []).find((y) => y.id === x.id); if (f) x.cell = f.cell || null; });
                if (!S.closed) { draw(); paintCard(); }
                if (!opts.stay) api.close();
                // Back on the page at the step that makes it, with what to do with it beside: it was under the chat box.
                if (!opts.stay && body.cell && ws.follow) requestAnimationFrame(() => ws.follow.goTo(body.cell));
                const moving = target && target !== before ? followers(id, before) : [];
                const building = Boolean(body.job_id) || !(body.view.data || []).some((d) => d.id === target);
                if (opts.save) { saveWhenMade(n.name, target, body.cell); return; }
                ws.toast(n.name + " is now used for analysis" + (building ? "; it is being made." : "."),
                    moving.length ? { label: "Move " + moving.length + " step" + (moving.length === 1 ? "" : "s") + " to it",
                        run: async () => {
                            try {
                                const again = await postUse(id, moving.map((c) => c.id));
                                ws.apply(again.view);
                                ws.toast(moving.length === 1 ? "That step now works on " + n.name + "; run it again."
                                    : "Those steps now work on " + n.name + "; run them again.");
                            } catch (err) { ws.toast(err.message); }
                        } } : null);
            } catch (err) {
                ws.toast(err.message);
            }
        }

        function saveNode(id) {
            const f = facts(id);
            if (f.status === "lazy" || f.status === "failed") {
                use(id, { save: true });
                return;
            }
            ws.saveDataDialog();
        }

        /** "Save…" on a subset not made yet: made first, then Save data opens with it ticked. Not over another
         *  window, nor once its step failed or was stopped. */
        function saveWhenMade(name, target, cellId) {
            ws.toast("Making " + name + " first; Save data then opens.");
            const started = Date.now();
            const look = () => {
                const view = ws.view || {};
                if ((view.data || []).some((d) => d.id === target && !d.missing)) {
                    if (!document.querySelector(".sm-scrim")) ws.saveDataDialog();
                    return;
                }
                const cell = ((view.notebook || {}).cells || []).find((c) => c.id === cellId);
                const status = cell && cell.run && cell.run.status;
                if (!cell || ["failed", "cancelled", "interrupted"].includes(status) || Date.now() - started > 1800000) return;
                setTimeout(look, 400);
            };
            setTimeout(look, 400);
        }

        // -- the map -------------------------------------------------------------------------------

        let map = null;
        const work = ws.view.working || {};
        try {
            map = window.ScimapSubsetMap.create(stage, {
                notebookId: nbId, images: (work.images || []).map(String),
                onLayout: () => {},
                onShape: (polygon, image, at) => offerShape(polygon, image, at),
            });
        } catch (err) { map = null; }

        function polygonLeaf(polygon, image) {
            const leaf = { polygon };
            if (image !== null && image !== undefined && (work.images || []).length > 1) {
                leaf.image = image;
                leaf.imageId = work.image_column || "imageid";
            }
            leaf.x = work.x_column || "X_centroid";
            leaf.y = work.y_column || "Y_centroid";
            return leaf;
        }

        function drawShape(row, after) {
            if (!map) { ws.toast("The map is not available here."); return; }
            ws.toast("Draw around the cells on the map.");
            map.draw((polygon, image) => {
                row.leaf = polygonLeaf(polygon, image);
                after();
                map.clearShape();
            });
        }

        function offerShape(polygon, image, at) {
            const anchor = h("span.sb-point", { style: { left: at.x + "px", top: at.y + "px" } });
            document.body.append(anchor);
            setTimeout(() => anchor.remove(), 30000);
            const leaf = polygonLeaf(polygon, image);
            const items = [];
            if (S.sel && !(find(S.sel) || {}).system) {
                items.push({ label: "Add to the filter of " + find(S.sel).name, icon: "plus", onSelect: () => guard(S.sel, () => {
                    const n = find(S.sel);
                    const group = F().fromExpr(n.expr);
                    group.items.push({ kind: "row", neg: false, leaf });
                    change(() => { n.expr = F().toExpr(group); });
                    map.clearShape(); }) });
            }
            items.push({ label: "New subset of " + (S.sel ? find(S.sel).name : "All cells"), icon: "filter", onSelect: () => {
                const node = { id: newId(), parent: S.sel || null, name: nameFor(S.sel), expr: leaf, cell: null };
                change(() => { S.nodes.push(node); S.sel = node.id; });
                map.clearShape();
                use(node.id, { stay: true }); } });
            items.push({ label: "Discard the shape", icon: "x", onSelect: () => map.clearShape() });
            floatMenu(anchor, items);
        }

        // -- keys -----------------------------------------------------------------------------------

        sheet.el.addEventListener("keydown", (e) => {
            const typing = e.target.closest("input, textarea, [contenteditable]");
            const mod = e.metaKey || e.ctrlKey;
            if (mod && e.key.toLowerCase() === "z" && !typing) { e.preventDefault(); e.shiftKey ? redo() : undo(); return; }
            if (typing || mod || e.altKey) return;
            const n = S.sel ? find(S.sel) : null;
            if ((e.key === "Delete" || e.key === "Backspace") && n && !n.system) { e.preventDefault(); askRemove(card.querySelector(".sb-card-head .sb-icon") || card, n.id); }
            else if (e.key === "Enter" && n && !n.system && !e.target.closest("button")) { e.preventDefault(); rename(n.id); }
            else if (e.key.toLowerCase() === "n") { e.preventDefault(); addChild(n ? n.id : startParent()); }
            else if (e.key.toLowerCase() === "f") { e.preventDefault(); fit(true); }
            else if (e.key.toLowerCase() === "l" && map) { e.preventDefault(); map.toggleDrawing(); }
            else if ((e.key === "ArrowUp" || e.key === "ArrowDown" || e.key === "ArrowLeft" || e.key === "ArrowRight") && !e.target.closest(".sb-card")) {
                e.preventDefault();
                const here = S.sel || ROOT;
                if (e.key === "ArrowUp") select(n ? n.parent || ROOT : ROOT);
                else if (e.key === "ArrowDown") { const k = childrenOf(here)[0]; if (k) select(k.id); }
                else {
                    const sibs = childrenOf(n ? n.parent || ROOT : null);
                    const i = sibs.indexOf(n);
                    const next = sibs[i + (e.key === "ArrowRight" ? 1 : -1)];
                    if (next) select(next.id);
                }
            }
        });

        // The notebook under the sheet moves on (a build finishing): the marks follow it.
        const poll = setInterval(() => {
            if (ws.view === S.lastView) return;
            S.lastView = ws.view;
            draw();
            paintCardHead();
        }, 800);

        const api = {
            close: () => sheet.close(),
            focusNode: (id) => { if (id && find(id)) select(id); },
            __test: { S, select, addChild, change, remove, duplicate, evaluate, persist, fit, find, use },
        };
        open_ = api;

        // -- first paint ------------------------------------------------------------------------------
        loadFields("main").then(() => { if (editor) editor.refresh(S.summaries); });
        draw();
        paintCard();
        paintHead();
        requestAnimationFrame(() => { fit(false); evaluate(); });
        // Opened onto a subset steps work on (from its step card): it asks before editing.
        // Opened on a subset (its step card, a reload): its panel opens too, on the part it was on.
        // From the top bar the tree alone shows; after a reload the panel is back only where it was open.
        // Only if the user has not opened, chosen or closed anything first (cancelReopen).
        if (o.add) {
            const its = ((ws.view.subsets || {}).nodes || []).find((n) => o.add.data !== "main" && (n.data_id === o.add.data || "d_" + n.cell === o.add.data));
            addChild(its ? its.id : null, o.add);
        } else if (S.sel && !(find(S.sel) || {}).system) {
            reopen = setTimeout(() => { reopen = 0; if (!S.closed && S.sel && (o.again ? o.panel && !locked(S.sel) : o.node)) editNode(S.sel, o.panel || "cells"); }, 500);
        }
        remember(null);
        return api;
    }

    return { open, available, restore, get current() { return open_; } };
})();
