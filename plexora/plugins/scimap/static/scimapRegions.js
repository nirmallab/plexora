// Regions: the step's few lines in the notebook, the Regions menu, and the trip to the viewer.
//
// The regions are the projects' (one record, the ROI store), whatever made them: drawn in the viewer, drawn on
// the tissue map, imported from a file. Choosing and editing them happens on the Regions sheet
// (scimapRegionSheet.js); the step in the column says only what it uses and offers the sheet again. Its run is
// SCIMAP Pro's hl.syncFromViewer, one call per project. When the regions change in the viewer, the server notes
// it at once and the step follows when the notebook is idle (notebooks.sync_regions): the pending banner says
// what changed until it has.
window.ScimapRegions = (function () {
    "use strict";

    const { h, icon, button, n } = window.ScimapDom;
    const setups = new Map();
    const DRAW_KEY = "plexora:scimap-draw";
    const ARRIVAL_KEY = "plexora:roi-arrival";
    const SOURCES = { viewer: "the viewer", notebook: "the tissue map", qupath: "QuPath", omero: "OMERO", geojson: "files" };

    function base() {
        const r = document.getElementById("sm_workspace");
        return ((r && r.dataset.base) || "/plugins/scimap").replace(/\/$/, "");
    }

    async function json(path, init) {
        const response = await fetch(base() + path, init);
        let body = null;
        try { body = await response.json(); } catch (err) { body = null; }
        if (!response.ok || !body || body.success === false) {
            throw new Error((body && body.message) || ("The server answered " + response.status));
        }
        return body;
    }

    function load(notebookId, cellId, fresh) {
        const key = notebookId + "|" + (cellId || "");
        if (fresh || !setups.has(key)) {
            const promise = json("/api/notebooks/" + encodeURIComponent(notebookId) + "/regions/setup" +
                (cellId ? "?cell=" + encodeURIComponent(cellId) : "")).then((a) => a.setup);
            promise.catch(() => setups.delete(key));
            setups.set(key, promise);
        }
        return setups.get(key);
    }

    /** Forget what was read, so the next draw asks again (a poll saw the regions change). */
    function reset() { setups.clear(); }

    function plural(count, word) {
        return n(count) + " " + word + (count === 1 ? "" : "s");
    }

    function sheet(ctx, mode, origin) {
        const ws = window.__scimap;
        if (window.ScimapRegionSheet) window.ScimapRegionSheet.open(ws, { mode, origin });
    }

    // -- the step's body ---------------------------------------------------------------------------------------

    /** What the step uses, in a few lines, and the way to the sheet. Its settings and an unrun step show the same. */
    function summary(cell, ctx) {
        const wrap = h("div.sm-rg-sum", { "data-guide": "regions.form" },
            h("p.sm-rg-sum-wait", null, h("span.sm-spin"), "Reading the regions…"));
        load(ctx.nb.id, cell.id).then((setup) => paint(wrap, setup, cell, ctx)).catch((err) => {
            wrap.innerHTML = "";
            wrap.append(h("div.sm-failure", null, h("p", null, err.message)));
        });
        return wrap;
    }

    function paint(wrap, setup, cell, ctx) {
        wrap.innerHTML = "";
        const skip = setup.skip || {};
        const all = (setup.regions || []).filter((r) => !r.qc && !r.solid);
        const used = all.filter((r) => !(skip[r.project] || []).includes(r.id));
        const edit = (e) => sheet(ctx, "browse", e && e.currentTarget);
        if (!all.length) {
            wrap.append(h("div.sm-rg-sum-empty", null,
                h("span.sm-rg-sum-icon", null, icon("map")),
                h("div.sm-rg-sum-text", null, h("strong", null, "No regions yet"),
                    h("span", null, "Draw them on the tissue map or in the viewer, or import a QuPath or OMERO file.")),
                h("div.sm-rg-sum-actions", null,
                    button("Add regions", { kind: "primary", class: "sm-btn-sm", icon: "plus",
                        onclick: (e) => menu(window.__scimap, e.currentTarget) }))));
            return;
        }
        const images = new Map();
        used.forEach((r) => images.set(r.image, (images.get(r.image) || 0) + 1));
        const sources = [...new Set(used.map((r) => r.origin || "viewer"))].map((s) => SOURCES[s] || s);
        const left = all.length - used.length;
        const label = ((cell.run || {}).effective || {}).label || (cell.params || {}).label || setup.label;
        const many = setup.images.length > 1;
        const chips = [...images.entries()].slice(0, 8).map(([image, count]) =>
            h("span.sm-rg-chip", null, h("span.sm-rg-chip-name", null, image), h("span.sm-rg-chip-n", null, n(count))));
        if (images.size > 8) chips.push(h("span.sm-rg-chip.is-more", null, "+" + (images.size - 8)));
        // h() children: a null is left out (Element.append would write "null").
        wrap.append(h("div", { style: { display: "contents" } }, h("div.sm-rg-sum-main", null,
            h("span.sm-rg-sum-icon", null, icon("map")),
            h("div.sm-rg-sum-text", null,
                h("strong", null, plural(used.length, "region") + (many ? " on " + plural(images.size, "image") : "")),
                h("span", null, [left ? left + " left out" : null, sources.length ? "from " + sources.join(", ") : null]
                    .filter(Boolean).join(" · "))),
            h("div.sm-rg-sum-actions", null,
                button("Edit regions", { kind: "primary", class: "sm-btn-sm", icon: "map", onclick: edit }),
                h("button.sm-icon-btn", { type: "button", "aria-label": "Add regions", "data-tooltip": "Add regions",
                    onclick: (e) => menu(window.__scimap, e.currentTarget) }, icon("plus")))),
        many ? h("div.sm-rg-chips", null, chips) : null,
        h("p.sm-rg-sum-cols", null, "Columns ", h("code", null, label), " · ", h("code", null, label + "_name"),
            (setup.supports || {}).region_ids && (cell.params || {}).ids ? [" · ", h("code", null, label + "_id")] : null)));
    }

    /** Kept for the cells' settings branch: the sheet is where regions are chosen. */
    function form(cell, ctx) { return summary(cell, ctx); }

    /** The banner of a done step whose regions changed in the viewer. */
    function pendingBanner(cell, ctx) {
        const pending = cell.pending;
        if (!pending) return null;
        return h("div.sm-banner.sm-regions-pending", { role: "status" }, icon("refresh"),
            h("span.sm-banner-text", null, h("strong", null, "The regions changed in the viewer: "),
                (pending.text || "regions changed") + ". The columns update when the notebook is idle."),
            button("Update now", { class: "sm-btn-sm", onclick: () => ctx.run(cell.id) }));
    }

    // -- the Regions menu ------------------------------------------------------------------------------------------

    function menu(ws, anchor) {
        if (!ws) return;
        const step = (ws.view.notebook.cells || []).some((c) => c.tool === "regions");
        const items = [
            { heading: true, label: "Add regions" },
            { label: "Draw in the viewer", icon: "external", onSelect: () => drawInViewer(ws, anchor) },
            { label: "Draw on the tissue map", icon: "lasso", onSelect: () => window.ScimapRegionSheet.open(ws, { mode: "draw", origin: anchor }) },
            { sep: true },
            { heading: true, label: "Import regions" },
            { label: "From Plexora", icon: "map", onSelect: () => window.ScimapRegionSheet.open(ws, { mode: "browse", origin: anchor }) },
            { label: "From QuPath or OMERO", icon: "upload", onSelect: () => window.ScimapRegionSheet.open(ws, { mode: "import", origin: anchor }) },
        ];
        if (step) {
            items.push({ sep: true });
            items.push({ label: "Edit regions", icon: "rename", onSelect: () => window.ScimapRegionSheet.open(ws, { mode: "browse", origin: anchor }) });
        }
        ws.menu(anchor, items);
    }

    // -- the trip to the viewer and back ---------------------------------------------------------------------------

    /**
     * To the viewer with the ROI tool open and the pen in hand. With several images, which one is asked first
     * (unless `image` names it). The regions already there are noted, so the ones drawn are known on return.
     */
    async function drawInViewer(ws, anchor, image, options) {
        const context = ws.view.notebook.context || {};
        const projects = context.projects || [];
        let setup = null;
        try { setup = await load(ws.notebookId, null, true); } catch (err) { setup = null; }
        const images = setup ? setup.images : projects.map((p) => ({ name: p, project: p }));
        const go = (entry) => {
            const project = entry.project || entry.name;
            const known = setup ? setup.regions.filter((r) => r.project === project).map((r) => r.id) : null;
            try {
                window.sessionStorage.setItem(ARRIVAL_KEY, JSON.stringify({ project, tool: "freehand", at: Date.now(),
                    edit: Boolean(options && options.edit) }));
                window.sessionStorage.setItem(DRAW_KEY, JSON.stringify({ notebook_id: ws.notebookId, project, image: entry.name,
                    known, title: ws.view.notebook.title, at: Date.now() }));
            } catch (err) { /* the trip still works; nothing is armed */ }
            const open = window.ScimapRegionSheet && window.ScimapRegionSheet.current;
            if (open) open.close();
            ws.lastProject = project;
            ws.leaveReturn();
            ws.go(ws.viewerHref(project, "tool=roi"));
        };
        const named = image && images.find((i) => i.name === image);
        if (named || images.length === 1) { go(named || images[0]); return; }
        if (!anchor) { go(images[0]); return; }
        window.ScimapUi.pickList(anchor, { title: "Draw on which image?", noun: "images", value: null,
            items: images.map((i) => ({ value: i.name, label: i.name, hint: i.regions ? plural(i.regions, "region") : "" })),
            onChange: (v) => go(images.find((i) => i.name === v)) });
    }

    /**
     * Back from drawing in the viewer: regions drawn there join by themselves -- a Regions step that exists
     * follows the viewer (sync), and one is made, and run, only when something was drawn.
     */
    async function afterViewer(ws) {
        let note = null;
        try { note = JSON.parse(window.sessionStorage.getItem(DRAW_KEY) || "null"); } catch (err) { note = null; }
        if (!note || note.notebook_id !== ws.notebookId) return;
        try { window.sessionStorage.removeItem(DRAW_KEY); } catch (err) { /* once is enough */ }
        if (Date.now() - (note.at || 0) > 6 * 60 * 60 * 1000) return;
        let setup;
        try { setup = await load(ws.notebookId, null, true); } catch (err) { return; }
        const known = new Set(note.known || []);
        const fresh = setup.regions.filter((r) => r.project === note.project && !known.has(r.id));
        if (!fresh.length) return;
        const step = (ws.view.notebook.cells || []).filter((c) => c.tool === "regions").pop();
        if (step) {
            ws.toast(plural(fresh.length, "region") + " drawn in the viewer joined Regions.");
            return;
        }
        try {
            const answer = await json("/api/notebooks/" + encodeURIComponent(ws.notebookId) + "/regions/save", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ step: {}, run: true }) });
            reset();
            ws.apply(answer.view);
            if (answer.cell) { ws.select(answer.cell); ws.focusCell(answer.cell, true); }
            ws.toast(plural(fresh.length, "region") + " drawn in the viewer. Labelling the cells…");
        } catch (err) {
            ws.toast(err.message);
        }
    }

    /** The toast's Undo after a save: the regions as they were, where nobody has changed them since. */
    async function undoSave(ws) {
        try {
            const answer = await json("/api/notebooks/" + encodeURIComponent(ws.notebookId) + "/regions/undo",
                { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
            reset();
            ws.apply(answer.view);
            ws.toast(answer.left && answer.left.length ? "Undone, except on " + answer.left.join(", ") + ", changed since."
                : "Regions put back as they were.");
        } catch (err) {
            ws.toast(err.message);
        }
    }

    return { form, summary, pendingBanner, menu, drawInViewer, afterViewer, undoSave, reset };
})();
