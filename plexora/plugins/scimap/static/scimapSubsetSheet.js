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

    // Element.append() writes null as the text "null"; h() skips it. This does as h() does.
    const put = (el, ...kids) => el.append(...kids.filter((k) => k !== null && k !== undefined && k !== false));

    function available(ws) {
        return Boolean(ws && ws.view && ws.view.subsets && ws.view.subsets.tree);
    }

    function wire(node) {
        const out = { id: node.id, parent: node.parent || null, name: node.name, expr: node.expr || null };
        if (node.note) out.note = node.note;
        if (node.system) out.system = true;
        return out;
    }

    function newId() {
        const a = new Uint8Array(4);
        (window.crypto || {}).getRandomValues ? window.crypto.getRandomValues(a) : a.forEach((_, i) => { a[i] = Math.random() * 256; });
        return "s_" + Array.from(a, (b) => b.toString(16).padStart(2, "0")).join("");
    }

    function open(ws, options) {
        if (open_) { open_.focusNode(options && options.node); return open_; }
        const o = options || {};
        const nbId = ws.notebookId;
        const S = {
            nodes: ((ws.view.subsets || {}).nodes || []).map((n) => Object.assign(wire(n), { cell: n.cell || null })),
            sel: o.node || null, counts: { total: (ws.view.working || {}).n_cells || null, nodes: {} },
            summaries: new Map(), undo: [], redo: [], fields: new Map(), seq: 0, closed: false, error: "",
            collapsed: new Set(), lastView: ws.view,
        };
        if (S.sel && !S.nodes.some((n) => n.id === S.sel)) S.sel = null;

        // -- the page --------------------------------------------------------------------------

        const title = window.ScimapSheet.title(icon("filter"), "Subsets", "");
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
            onEscape: (e) => {
                if (renaming) { renaming.cancel(); return true; }
                if (S.sel) { select(null); return true; }
                return false;
            },
            onClose: () => { flush(); S.closed = true; clearInterval(poll); },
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
        let lastPos = {}, dragging = false, renaming = null, arrive = sheet.grew ? 200 : 0;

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
        const STATUS = {
            lazy: ["Lazy", "A definition: counted on demand, nothing is copied until it is used."],
            unsaved: ["Not saved", "Built in the notebook's folder for the steps on it; Save to keep it among your files."],
            saved: ["Saved", "Kept among your files."],
            outdated: ["Out of date", "Its filter, or one above it, changed since it was built; it is rebuilt before the next step on it runs."],
            running: ["Building", "Its Subset step is running."],
            failed: ["Not built", "Its Subset step failed; open the step for the reason."],
        };

        function nodeHTML(el, d) {
            el.textContent = "";
            if (d.data.id === ROOT) {
                el.className = "sb-node is-root" + (!S.sel ? " is-sel" : " is-onpath");
                const images = (ws.view.working || {}).images || [];
                el.append(h("div.sb-nm", null, icon("database", "xs"), h("span.sb-name", null, "All cells")),
                    h("div.sb-count", null, h("b", null, fmt(S.counts.total)), h("span", null, images.length > 1 ? images.length + " images" : "")),
                    h("div.sb-bar"),
                    h("div.sb-rule.is-muted", null, childrenOf(ROOT).length ? childrenOf(ROOT).length + " subset" + (childrenOf(ROOT).length === 1 ? "" : "s") + " below" : "Add a subset below"),
                    addButton(ROOT));
                return;
            }
            const n = d.data.n;
            const c = S.counts.nodes[n.id] || {};
            const f = facts(n.id);
            const kids = childrenOf(n.id).length;
            const shut = S.collapsed.has(n.id);
            const err = c.error;
            el.className = "sb-node sb-st-" + f.status + (S.sel === n.id ? " is-sel" : "") + (onPath.has(n.id) ? " is-onpath" : "")
                + (err ? " is-error" : "") + (n.system ? " is-system" : "");
            const [word, tip] = STATUS[f.status] || STATUS.lazy;
            put(el,
                h("div.sb-nm", null, h("span.sb-name", null, n.name),
                    f.users ? h("span.sb-users", { "data-tooltip": f.users + " step" + (f.users === 1 ? "" : "s") + " work on it" }, icon("play", "xs"), String(f.users)) : null,
                    h("span.sb-mark", { "data-tooltip": word + ": " + tip, "aria-label": word })),
                h("div.sb-count", null, h("b", null, err ? "–" : fmt(c.kept)), h("span", null, err ? "" : pct(c.share))),
                h("div.sb-bar", null, h("i", { style: { width: err || c.share === undefined || c.share === null ? "0%" : Math.max(1, Math.round(c.share * 100)) + "%" } })),
                h("div.sb-rule" + (n.expr ? "" : ".is-muted"), { "data-tooltip": err || null }, err ? err : F().words(n.expr, gated())),
                kids ? h("button.sb-fold" + (shut ? ".is-shut" : ""), { type: "button", "aria-label": shut ? "Expand" : "Collapse",
                    onclick: (e) => { e.stopPropagation(); shut ? S.collapsed.delete(n.id) : S.collapsed.add(n.id); draw(); } },
                shut ? "+" + descendants(n.id).length : icon("minus", "xs")) : null,
                addButton(n.id),
                h("button.sb-more", { type: "button", "aria-label": "More for " + n.name, onclick: (e) => { e.stopPropagation(); nodeMenu(e.currentTarget, n.id); } }, icon("dots", "xs")));
        }

        function addButton(parent) {
            return h("button.sb-add", { type: "button", "aria-label": "Add a subset of " + (parent === ROOT ? "All cells" : (find(parent) || {}).name),
                "data-tooltip": "Add a subset (N)", onclick: (e) => { e.stopPropagation(); addChild(parent === ROOT ? null : parent); } }, icon("plus", "xs"));
        }

        let onPath = new Set();
        function draw() {
            const root = d3.hierarchy(layoutData());
            d3.tree().nodeSize([COL, ROW]).separation((a, b) => (a.parent === b.parent ? 1 : 1.12))(root);
            const nodes = root.descendants();
            const pos = {};
            nodes.forEach((d) => { pos[d.data.id] = { x: d.x, y: d.y }; });
            const prev = lastPos, first = !prev[ROOT], T = dur(280);
            lastPos = pos;
            onPath = new Set(S.sel ? [ROOT, ...pathOf(S.sel).map((n) => n.id)] : []);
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
                el.onclick = (e) => { if (e.target.closest("button")) return; select(d.data.id === ROOT ? null : d.data.id); };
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

        function room() {
            const r = map ? map.insets() : { right: 0, bottom: 0 };
            return { left: 24, top: 24, right: canvas.clientWidth - 24 - (r.right > canvas.clientWidth / 2 ? 0 : r.right),
                bottom: canvas.clientHeight - 24 - (r.right > canvas.clientWidth / 2 ? r.bottom : 0) };
        }

        function ensureVisible(p) {
            if (!canvas.clientWidth) return;
            const t = d3.zoomTransform(canvas), box = room();
            const x0 = t.applyX(p.x), x1 = t.applyX(p.x + NODE_W), y0 = t.applyY(p.y), y1 = t.applyY(p.y + NODE_H);
            let dx = 0, dy = 0;
            if (x0 < box.left) dx = box.left - x0; else if (x1 > box.right) dx = box.right - x1;
            if (y1 > canvas.clientHeight - 24) dy = canvas.clientHeight - 24 - y1;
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
                change(() => { find(id).parent = over === ROOT ? null : over; });
                const node = find(id);
                ws.toast(node.name + " is now taken from " + (node.parent ? find(node.parent).name : "All cells") + ".");
            };
            const up = () => end(false);
            const kd = (ev) => { if (ev.key === "Escape") { ev.preventDefault(); ev.stopPropagation(); end(true); } };
            document.addEventListener("pointermove", mv); document.addEventListener("pointerup", up); document.addEventListener("keydown", kd, true);
        }

        // -- changes, undo, saving ------------------------------------------------------------------

        const snapshot = () => JSON.stringify({ nodes: S.nodes, sel: S.sel });
        function restore(text) {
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
            if (repaintCard) paintCard();
            paintHead();
            evaluateSoon();
            persistSoon();
        }
        function undo() { if (!S.undo.length) return; S.redo.push(snapshot()); restore(S.undo.pop()); }
        function redo() { if (!S.redo.length) return; S.undo.push(snapshot()); restore(S.redo.pop()); }

        let saveTimer = 0, saveRun = Promise.resolve();
        function persistSoon() { clearTimeout(saveTimer); saving.textContent = "Saving…"; saveTimer = setTimeout(persist, 600); }
        function persist() {
            clearTimeout(saveTimer);
            const nodes = S.nodes.map(wire);
            saveRun = saveRun.then(async () => {
                const answer = await ws.op({ op: "set_subsets", nodes }, { quiet: true });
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
            const asked = S.sel && editor ? editor.variables() : [];
            const describe = asked.slice(0, 8).map((v) => Object.assign({ node: parent, bins: 40 },
                v.obs ? { obs: v.obs } : { marker: v.marker, layer: v.layer || null }));
            try {
                const url = window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/evaluate");
                const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ nodes: S.nodes.map(wire), selected: S.sel, describe }) });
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
                if (map) map.setMask(S.sel ? (arrays.mask || new Uint8Array(0)) : null, meta.total);
            } catch (err) {
                if (seq !== S.seq || S.closed) return;
                S.error = err.message;
            }
            draw();
            paintResult();
            if (editor) editor.refresh(S.summaries);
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

        function pickVariable(anchor, done) {
            const base = baseOf(S.sel);
            const fields = S.fields.get(base) || { columns: [], markers: [], layers: [] };
            const roleGroup = { labels: "Cell types and clusters", clusters: "Cell types and clusters", regions: "ROIs",
                samples: "Samples", flags: "Quality", neighborhoods: "Neighbourhoods", same: "Cell types and clusters" };
            const skip = new Set([fields.x_column, fields.y_column].filter(Boolean));
            const groups = new Map();
            const add = (group, item) => { if (!groups.has(group)) groups.set(group, []); groups.get(group).push(item); };
            (fields.columns || []).forEach((c) => {
                const group = c.kind === "category" ? roleGroup[c.role] || (c.name === fields.image_column ? "Images" : "Metadata")
                    : c.kind === "number" ? (skip.has(c.name) ? "Position" : "Measurements") : "Text";
                const hint = c.kind === "category" ? (c.n ? c.n + " values" : "") : c.kind === "number" ? "number" : "text";
                add(group, { label: c.name, hint, variable: { type: "obs", name: c.name } });
            });
            const layers = ["X", ...(fields.layers || []).filter((l) => l !== fields.gated && l !== "X")];
            let layer = layers.includes("log") ? "log" : "X";
            (fields.markers || []).forEach((m) => add("Markers", { label: m, marker: true, variable: { type: "marker", name: m } }));
            if (fields.gated) (fields.markers || []).filter((m) => !(fields.stains || []).includes(m))
                .forEach((m) => add("Gates", { label: m + " gate", hint: "positive or negative", variable: { type: "gate", name: m } }));
            add("Drawn on the map", { label: "A shape on the tissue", hint: "lasso", variable: { type: "polygon" } });
            const order = ["Cell types and clusters", "ROIs", "Markers", "Gates", "Measurements", "Samples", "Images", "Metadata", "Quality",
                "Neighbourhoods", "Position", "Text", "Drawn on the map"];
            let query = "";
            const list = h("div.sb-vars", { role: "listbox" });
            const search = h("input.sb-input.sb-vsearch", { type: "search", placeholder: "Find a column, marker or gate", spellcheck: "false",
                oninput: () => { query = search.value.trim().toLowerCase(); paint(); },
                onkeydown: (e) => { if (e.key === "Enter") { const first = list.querySelector(".sb-var-item"); if (first) first.click(); } } });
            const layerSeg = layers.length > 1 ? UI().segmented({ label: "Marker values from", value: layer,
                choices: layers.map((l) => ({ value: l, label: l === "X" ? "X" : l })), onChange: (v) => { layer = v; } }) : null;
            function paint() {
                list.textContent = "";
                let shown = 0;
                order.filter((g) => groups.has(g)).forEach((g) => {
                    const items = groups.get(g).filter((it) => !query || it.label.toLowerCase().includes(query));
                    if (!items.length) return;
                    list.append(h("div.sb-var-group", null, g, g === "Markers" && layerSeg ? layerSeg.node : null));
                    items.slice(0, query ? 200 : g === "Markers" || g === "Gates" ? 60 : 200).forEach((it) => {
                        shown += 1;
                        list.append(h("button.sb-var-item", { type: "button", role: "option",
                            onclick: () => { UI().close(); const v = Object.assign({}, it.variable);
                                if (v.type === "marker") v.layer = layer === "X" ? null : layer; done(v); } },
                        h("span", null, it.label), it.hint ? h("span.sb-var-hint", null, it.hint) : null));
                    });
                });
                if (!shown) list.append(h("div.sb-vempty", null, "Nothing matches."));
            }
            paint();
            UI().float(anchor, h("div.sb-varpick", null, search, list), { width: 320, onClose: () => { if (editor) setTimeout(() => editor && editor.settle(), 0); } });
            requestAnimationFrame(() => search.focus());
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
            card.append(h("button.sb-from", { type: "button", onclick: () => select(n.parent || null) },
                h("span.sb-from-label", null, "From"), h("span.sb-from-name", null, parent ? parent.name : "All cells"),
                h("span.sb-from-count", null, fmt(parent ? (S.counts.nodes[parent.id] || {}).kept : S.counts.total) + " cells")));
            const filterBox = h("div.sb-filter");
            if (n.system) {
                filterBox.append(h("p.sb-note", null, "Made by Prepare: every cell except those with unmeasured values. It cannot be edited; add subsets beneath it."));
                card.append(filterBox);
            } else {
                card.append(h("div.sb-section-label", null, "Keep the cells where"), filterBox);
                editor = F().editor(filterBox, {
                    fields: () => S.fields.get(baseOf(S.sel)) || S.fields.get("main"),
                    gated, parentName: () => (parent ? parent.name : "All cells"),
                    onChange: (group) => { const expr = F().toExpr(group); change(() => { find(S.sel).expr = expr; }, true); },
                    pickVariable: (anchor, done) => loadFields(baseOf(S.sel)).then(() => pickVariable(anchor, done)),
                    drawOnMap: (row, after) => drawShape(row, after),
                });
                editor.set(F().fromExpr(n.expr));
                loadFields(baseOf(S.sel)).then(() => { if (editor && editorFor === n.id) editor.refresh(S.summaries); });
            }
            resultNode = h("div.sb-result");
            card.append(resultNode);
            paintResult();
            card.append(h("div.sb-card-foot", null,
                h("button.sb-btn.is-primary.sb-use", { type: "button", onclick: () => use(n.id) }, icon("play", "xs"), h("span", null, "Use for analysis")),
                h("button.sb-btn.sb-save", { type: "button", disabled: n.system ? true : null, onclick: () => saveNode(n.id) }, icon("save", "xs"), h("span", null, "Save…"))));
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

        function paintRootCard() {
            const total = S.counts.total;
            const images = (ws.view.working || {}).images || [];
            const top = childrenOf(ROOT);
            card.append(
                h("div.sb-card-head", null, h("div.sb-card-title", null, "All cells")),
                h("p.sb-root-count", null, h("b", null, fmt(total)), " cells", images.length > 1 ? " in " + images.length + " images" : ""),
                h("p.sb-note", null, "A subset keeps the cells of the one above it that meet its filter: on any column, a marker's expression, a gate or a shape on the map. "
                    + "It is a definition until you use it for analysis; then it is built once."),
                h("button.sb-btn.is-primary.sb-add-first", { type: "button", onclick: () => addChild(startParent()) }, icon("plus", "xs"),
                    h("span", null, startParent() ? "Add a subset of " + find(startParent()).name : "Add a subset")));
            if (top.length) {
                card.append(h("div.sb-section-label", null, "Subsets"));
                const list = h("div.sb-quick");
                top.forEach((n) => {
                    const c = S.counts.nodes[n.id] || {};
                    list.append(h("button.sb-quick-row", { type: "button", onclick: () => select(n.id) },
                        h("span.sb-quick-name", null, n.name), h("span.sb-quick-count", null, fmt(c.kept))));
                });
                card.append(list);
            }
            resultNode = null;
        }

        function paintResult() {
            if (!resultNode || !S.sel) return;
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
                h("div.sb-result-big", null, h("b", null, fmt(c.kept)), h("span", null, " cells")),
                h("div.sb-result-sub", null, pct(c.share) + " of " + (parent ? parent.name : "All cells")
                    + (parent && S.counts.total ? " · " + pct((c.kept || 0) / S.counts.total) + " of all cells" : "")),
                n && n.expr ? h("p.sb-reading", null, "Reads: ", F().words(n.expr, gated())) : null);
        }

        function paintHead() {
            undoBtn.disabled = !S.undo.length;
            redoBtn.disabled = !S.redo.length;
            const count = S.nodes.filter((n) => !n.system).length;
            title.setSub(count ? count + " subset" + (count === 1 ? "" : "s") : "");
        }

        // -- actions ---------------------------------------------------------------------------------

        function select(id) {
            if (id === ROOT) id = null;
            if (S.sel === id) return;
            S.sel = id;
            draw();
            paintCard();
            evaluateSoon();
        }

        /** Where a new subset goes when none is chosen: under Measured cells when Prepare left cells out. */
        function startParent() { const v = S.nodes.find((x) => x.system); return v ? v.id : null; }

        function nameFor(parent) {
            const taken = new Set(S.nodes.map((n) => n.name));
            for (let i = S.nodes.length + 1; ; i += 1) { const name = "Subset " + i; if (!taken.has(name)) return name; }
        }

        function addChild(parent) {
            const node = { id: newId(), parent: parent || null, name: nameFor(parent), expr: null, cell: null };
            if (parent) S.collapsed.delete(parent);
            change(() => { S.nodes.push(node); S.sel = node.id; });
            requestAnimationFrame(() => {
                const b = card.querySelector(".sb-adds .sb-link");
                if (b) b.click();
            });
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

        async function use(id) {
            const n = find(id);
            if (!n) return;
            if (!n.system && !n.expr && !pathOf(id).some((x) => x.expr)) {
                ws.toast(n.name + " keeps every cell: give it a filter first.");
                return;
            }
            await flush();
            try {
                const response = await fetch(window.ScimapApi.url("/api/notebooks/" + encodeURIComponent(nbId) + "/subsets/use"),
                    { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ node: id }) });
                const body = await response.json();
                if (!response.ok || body.success === false) throw new Error(body.message || "It could not be used.");
                ws.apply(body.view);
                S.nodes.forEach((x) => { const f = (body.view.subsets.nodes || []).find((y) => y.id === x.id); if (f) x.cell = f.cell || null; });
                draw(); paintCard(false);
                ws.toast(body.job_id ? "Building " + n.name + "; new steps start on it." : "New steps start on " + n.name + ".");
            } catch (err) {
                ws.toast(err.message);
            }
        }

        function saveNode(id) {
            const f = facts(id);
            if (f.status === "lazy" || f.status === "failed") {
                use(id).then(() => ws.toast("Save it once it is built: it is then listed in Save data."));
                return;
            }
            ws.saveDataDialog();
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
                items.push({ label: "Add to the filter of " + find(S.sel).name, icon: "plus", onSelect: () => {
                    const n = find(S.sel);
                    const group = F().fromExpr(n.expr);
                    group.items.push({ kind: "row", neg: false, leaf });
                    change(() => { n.expr = F().toExpr(group); });
                    map.clearShape(); } });
            }
            items.push({ label: "New subset of " + (S.sel ? find(S.sel).name : "All cells"), icon: "filter", onSelect: () => {
                const node = { id: newId(), parent: S.sel || null, name: nameFor(S.sel), expr: leaf, cell: null };
                change(() => { S.nodes.push(node); S.sel = node.id; });
                map.clearShape(); } });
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
                if (e.key === "ArrowUp") select(n ? n.parent || null : null);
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
        return api;
    }

    return { open, available };
})();
