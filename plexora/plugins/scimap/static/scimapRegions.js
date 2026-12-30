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
        if (window.ScimapRegionSheet) window.ScimapRegionSheet.open(ws, { mode, origin,
            project: (ws && ws.lastProject) || null });
    }

    // -- the step's body ---------------------------------------------------------------------------------------

    /** What the step uses, in a few lines, and the way to the sheet. Its settings and an unrun step show the same. */
    function summary(cell, ctx) {
        const wrap = h("div.sm-rg-sum", { "data-guide": "regions.form" },
            h("p.sm-rg-sum-wait", null, h("span.sm-spin"), "Reading the ROIs…"));
        load(ctx.nb.id, cell.id).then((setup) => paint(wrap, setup, cell, ctx)).catch((err) => {
            wrap.innerHTML = "";
            wrap.append(h("div.sm-failure", null, h("p", null, err.message)));
        });
        return wrap;
    }

    function paint(wrap, setup, cell, ctx) {
        wrap.innerHTML = "";
        const skip = setup.skip || {};
        const all = (setup.regions || []).filter((r) => !r.solid);
        const qc = new Set(setup.qc_chosen || []);
        const used = all.filter((r) => !(skip[r.project] || []).includes(r.id) && (!r.qc || qc.has(r.category)));
        // The way to the sheet is the step's footer's (`form`, or the finished step's footer): it says Add ROIs
        // until there are some.
        if (wrap.__onRegions) wrap.__onRegions(all.length);
        if (!all.length) {
            wrap.append(h("div.sm-rg-sum-empty", null,
                h("span.sm-rg-sum-icon", null, icon("map")),
                h("div.sm-rg-sum-text", null, h("strong", null, "No ROIs yet"),
                    h("span", null, "Draw them over the cells or in the viewer, or import them."))));
            return;
        }
        const images = new Map();
        used.forEach((r) => images.set(r.image, (images.get(r.image) || 0) + 1));
        const sources = [...new Set(used.map((r) => r.origin || "viewer"))].map((s) => SOURCES[s] || s);
        const left = all.length - used.length;
        const label = ((cell.run || {}).effective || {}).label || (cell.params || {}).label || setup.label;
        const many = setup.images.length > 1;
        const done = (cell.run || {}).status === "done";
        const head = h("div.sm-rg-sum-main", null,
            h("span.sm-rg-sum-icon", null, icon("map")),
            h("div.sm-rg-sum-text", null,
                h("strong", null, (done ? "Cells labeled by " : "") + plural(used.length, "ROI") + (many ? " on " + plural(images.size, "image") : "")),
                h("span", null, [sources.length ? "From " + sources.join(", ") : null, left ? n(left) + " more in Plexora, not used" : null]
                    .filter(Boolean).join(" · "))));
        const body = h("div.sm-rg-out");
        wrap.append(head, body);
        if (!done) {
            body.append(h("p.sm-rg-sum-cols", null, "Run the step to label each cell by the ROI its center is in."));
            return;
        }
        body.append(h("p.sm-rg-sum-wait", null, h("span.sm-spin"), "Counting the labeled cells…"));
        outcome(ctx.nb.id, cell).then((out) => {
            body.innerHTML = "";
            if (!out) return;
            out.columns.forEach((col) => body.append(outcomeBlock(col, out)));
            if (out.names.length > 1) body.append(namesBlock(out));
            body.append(h("p.sm-rg-sum-cols", null, "Wrote ", ...out.written.flatMap((c, i) => (i ? [" · ", h("code", null, c)] : [h("code", null, c)])),
                " · each cell is in the ROI that holds its center"));
        }).catch((err) => { body.innerHTML = ""; body.append(h("p.sm-rg-sum-cols", null, err.message)); });
    }

    const outcomes = new Map();
    function outcome(notebookId, cell) {
        const key = notebookId + "|" + cell.id + "|" + ((cell.run || {}).finished_at || "");
        if (!outcomes.has(key)) {
            const p = json("/api/notebooks/" + encodeURIComponent(notebookId) + "/regions/outcome?cell=" + encodeURIComponent(cell.id))
                .then((a) => a.outcome);
            p.catch(() => outcomes.delete(key));
            outcomes.set(key, p);
        }
        return outcomes.get(key);
    }

    function pct(part, whole) {
        if (!whole) return "";
        const v = (100 * part) / whole;
        return (v > 0 && v < 0.1 ? "<0.1" : v.toFixed(v < 10 ? 1 : 0)) + "%";
    }

    /** One column's result: cells per category as bars, and the cells outside every ROI. */
    function outcomeBlock(col, out) {
        // One scale for every bar, the cells outside too: 1% never looks like 93%.
        const top = Math.max(1, col.outside || 0, col.none || 0, col.kept || 0, ...col.groups.map((g) => g.cells));
        const inside = col.groups.reduce((s, g) => s + g.cells, 0);
        const line = (swatch, name, cells, muted) => h("div.sm-rg-bar-row" + (muted ? ".is-muted" : ""), null,
            swatch, h("span.sm-rg-bar-name", null, name),
            h("span.sm-rg-bar-track", null, h("span.sm-rg-bar-fill", { style: { width: Math.max(1, (100 * cells) / top) + "%",
                background: muted ? null : (swatch && swatch.style.background) || null } })),
            h("span.sm-rg-bar-n", null, n(cells)), h("span.sm-rg-bar-pct", null, pct(cells, out.cells)));
        return h("section.sm-rg-outcol", null,
            h("div.sm-rg-outhead", null, h("strong", null, col.kind === "qc" ? "Quality-control ROIs" : "ROIs"),
                h("code", null, col.name),
                h("span", null, n(inside) + " of " + n(out.cells) + " cells inside (" + pct(inside, out.cells) + ")")),
            col.groups.map((g) => line(h("span.sm-rg-swatch", { style: { background: g.color || "#8a94a6" } }), g.label, g.cells, false)),
            col.outside ? line(h("span.sm-rg-swatch.is-none"), "Outside every ROI", col.outside, true) : null,
            col.kept ? line(h("span.sm-rg-swatch.is-none"), "Outside, label kept", col.kept, true) : null,
            col.none ? line(h("span.sm-rg-swatch.is-none"), "Image with no ROIs", col.none, true) : null);
    }

    /** Cells in each named ROI, the largest first. */
    function namesBlock(out) {
        const shown = out.names.slice(0, 8);
        return h("section.sm-rg-outcol", null,
            h("div.sm-rg-outhead", null, h("strong", null, "By ROI"), out.columns.filter((c) => c.kind !== "qc").length > 1 ? null : h("code", null, out.name_column || out.label + "_name")),
            h("div.sm-rg-chips.is-flat", null, shown.map((r) => h("span.sm-rg-chip", { title: r.image ? r.label + " on " + r.image : r.label },
                h("span.sm-rg-chip-name", null, r.image ? r.label + " · " + r.image : r.label), h("span.sm-rg-chip-n", null, n(r.cells)))),
            out.names.length > 8 ? h("span.sm-rg-chip.is-more", null, "+" + (out.names.length - 8)) : null));
    }

    /** The Regions sheet, from the step's footer: Edit ROIs, or Add ROIs while the projects have none. */
    function editButton(cell, ctx, opts) {
        const o = opts || {};
        const label = o.add ? "Add ROIs" : "Edit ROIs";
        const go = (e) => sheet(ctx, "browse", e && e.currentTarget);
        if (o.primary) return window.ScimapCells.opensButton(label, go, { icon: o.add ? "plus" : "map" });
        return button(label, { kind: "quiet", icon: "map", onclick: go });
    }

    /** An unrun step, or its settings: [what it uses, footer]. The footer's primary opens the sheet, where the ROIs
     *  are chosen and Save runs the step. */
    function form(cell, ctx) {
        const C = window.ScimapCells;
        const wrap = summary(cell, ctx);
        let primary = editButton(cell, ctx, { primary: true });
        const bar = C.stepBar(cell, ctx, { primary });
        wrap.__onRegions = (count) => {
            const next = editButton(cell, ctx, { primary: true, add: !count });
            primary.replaceWith(next);
            primary = next;
        };
        return [wrap, bar];
    }

    /** The banner of a done step whose regions changed in the viewer. */
    function pendingBanner(cell, ctx) {
        const pending = cell.pending;
        if (!pending) return null;
        return h("div.sm-banner.sm-regions-pending", { role: "status" }, icon("refresh"),
            h("span.sm-banner-text", null, h("strong", null, "The ROIs changed in the viewer: "),
                (pending.text || "ROIs changed") + ". The columns update when the notebook is idle."),
            button("Update now", { class: "sm-btn-sm", onclick: () => ctx.run(cell.id) }));
    }

    // -- the Regions menu ------------------------------------------------------------------------------------------

    /** The Regions sheet, on the image the notebook was last on (never opened: the first with an ROI).
     *  Drawing, the viewer and the file import are inside it. */
    function menu(ws, anchor) {
        if (!ws) return;
        let last = null;
        try { last = window.localStorage.getItem(LAST_IMAGE + ws.notebookId); } catch (err) { last = null; }
        window.ScimapRegionSheet.open(ws, { mode: "browse", origin: anchor,
            image: last || undefined, project: ws.lastProject || null });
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
            // A table-only project asks for its image first, as every way to the viewer does.
            if (ws.askImageFirst && ws.askImageFirst(project)) return;
            const known = setup ? setup.regions.filter((r) => r.project === project).map((r) => r.id) : null;
            try {
                window.sessionStorage.setItem(ARRIVAL_KEY, JSON.stringify({ project, tool: "freehand", at: Date.now(),
                    edit: Boolean(options && options.edit) }));
                window.sessionStorage.setItem(DRAW_KEY, JSON.stringify({ notebook_id: ws.notebookId, project, image: entry.name,
                    known, title: ws.view.notebook.title, at: Date.now() }));
            } catch (err) { /* the trip still works; nothing is armed */ }
            const open = window.ScimapRegionSheet && window.ScimapRegionSheet.current;
            if (open) open.close({ quiet: true });
            keepSheet(ws, entry.name);
            ws.lastProject = project;
            ws.leaveReturn();
            ws.go(ws.viewerHref(project, "tool=roi"));
        };
        const named = image && images.find((i) => i.name === image);
        if (named || images.length === 1) { go(named || images[0]); return; }
        if (!anchor) { go(images[0]); return; }
        window.ScimapUi.pickList(anchor, { title: "Draw on which image?", noun: "images", value: null,
            items: images.map((i) => ({ value: i.name, label: i.name, hint: i.regions ? plural(i.regions, "ROI") : "" })),
            onChange: (v) => go(images.find((i) => i.name === v)) });
    }

    /**
     * Back from drawing in the viewer: regions drawn there join by themselves -- a Regions step that exists
     * follows the viewer (sync), and one is made, and run, only when something was drawn.
     */
    // -- the sheet across a trip to the viewer -----------------------------------------------------------------
    const SHEET_KEY = "plexora:scimap-roi-sheet";
    const COMING = "sm-roi-sheet-coming";

    /** Leaving for the viewer with the ROI sheet open: note it (and its image), so the way back opens it again. */
    //: The image the ROI sheet was last on, per notebook: it opens there next time (owner 2026-12-04).
    const LAST_IMAGE = "plexora:scimap-roi-image:";

    function keepSheet(ws, image) {
        const open = window.ScimapRegionSheet && window.ScimapRegionSheet.current;
        if (!open && !image) return;
        const shown = image || (open && open.image);
        if (shown) { try { window.localStorage.setItem(LAST_IMAGE + ws.notebookId, shown); } catch (err) { /* private mode */ } }
        try {
            window.sessionStorage.setItem(SHEET_KEY, JSON.stringify({ notebook_id: ws.notebookId, href: window.location.pathname,
                image: image || open.image || null, at: Date.now() }));
        } catch (err) { /* the sheet just stays closed */ }
    }

    // On the way back the notebook is not shown before the sheet: the page stays blank under the loader until
    // the sheet is back in place (or a few seconds pass), so it reads as one step, not two.
    function holder() { return document.getElementById("sm_workspace"); }
    function released() { const r = holder(); if (r) r.classList.remove(COMING); }
    try {
        const note = JSON.parse(window.sessionStorage.getItem(SHEET_KEY) || "null");
        if (note && note.href === window.location.pathname && Date.now() - (note.at || 0) < 6 * 60 * 60 * 1000) {
            const r = holder();
            if (r) r.classList.add(COMING);
            setTimeout(released, 6000);
        }
    } catch (err) { /* shown as usual */ }

    function forgetSheet() {
        try { window.sessionStorage.removeItem(SHEET_KEY); } catch (err) { /* nothing kept */ }
    }

    function reopenSheet(ws) {
        let note = null;
        try {
            note = JSON.parse(window.sessionStorage.getItem(SHEET_KEY) || "null");
            window.sessionStorage.removeItem(SHEET_KEY);
        } catch (err) { note = null; }
        if (note && note.notebook_id === ws.notebookId && Date.now() - (note.at || 0) <= 6 * 60 * 60 * 1000
            && window.ScimapRegionSheet && !window.ScimapRegionSheet.current) {
            window.ScimapRegionSheet.open(ws, { mode: "browse", image: note.image || null, instant: true });
        }
        released();
    }

    /** Back from the viewer: new ROIs join (below), then the sheet opens again if it was open on the way out. */
    async function afterViewer(ws) {
        // The sheet first, at once; when the ROIs drawn there made a new step, it reads them again.
        reopenSheet(ws);
        if (await joinDrawn(ws)) {
            const open = window.ScimapRegionSheet && window.ScimapRegionSheet.current;
            if (open && open.reload) open.reload();
        }
    }

    async function joinDrawn(ws) {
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
            ws.toast(plural(fresh.length, "ROI") + " drawn in the viewer joined ROIs.");
            return;
        }
        // The step starts with what was just drawn: regions that were there before stay in Plexora, to import.
        const choices = {};
        if ((setup.supports || {}).region_pick) {
            const drawn = new Set(fresh.map((r) => r.project + "|" + r.id));
            choices.skip = {};
            setup.regions.filter((r) => !drawn.has(r.project + "|" + r.id)).forEach((r) => {
                (choices.skip[r.project] = choices.skip[r.project] || []).push(r.id);
            });
        }
        try {
            const answer = await json("/api/notebooks/" + encodeURIComponent(ws.notebookId) + "/regions/save", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ step: choices, run: true }) });
            reset();
            ws.apply(answer.view);
            if (answer.cell) { ws.select(answer.cell); ws.focusCell(answer.cell, true); }
            ws.toast(plural(fresh.length, "ROI") + " drawn in the viewer. Labeling the cells…");
            return true;
        } catch (err) {
            ws.toast(err.message);
        }
        return false;
    }

    /** An Outline regions step's outlines, kept as ROIs; `leaveOut`: [{image, region}] that are not the structure. */
    async function keepOutlines(ws, cellId, leaveOut) {
        const answer = await json("/api/notebooks/" + encodeURIComponent(ws.notebookId) + "/cells/" + encodeURIComponent(cellId)
            + "/keep-rois", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ leave_out: leaveOut || [] }) });
        reset();
        ws.apply(answer.view);
        if (ws.markRois) ws.markRois();
        const kept = Object.values(answer.kept || {}).reduce((s, x) => s + x, 0);
        ws.toast((kept ? plural(kept, "ROI") + " kept as " + answer.category + "." : "No new ROI.")
            + (answer.already ? " " + answer.already + " already there." : "")
            + ((answer.not_linked || []).length ? " Not linked to an image: " + answer.not_linked.join(", ") + "." : "")
            + (answer.ran && answer.ran.error ? " " + answer.ran.error : ""), { label: "Undo", run: () => undoSave(ws) });
        return answer;
    }

    /** The toast's Undo after a save: the regions as they were, where nobody has changed them since. */
    async function undoSave(ws) {
        try {
            const answer = await json("/api/notebooks/" + encodeURIComponent(ws.notebookId) + "/regions/undo",
                { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
            reset();
            ws.apply(answer.view);
            ws.toast(answer.left && answer.left.length ? "Undone, except on " + answer.left.join(", ") + ", changed since."
                : "ROIs put back as they were.");
        } catch (err) {
            ws.toast(err.message);
        }
    }

    return { form, summary, editButton, pendingBanner, menu, drawInViewer, afterViewer, keepSheet, forgetSheet, reopenSheet, undoSave, keepOutlines, reset };
})();
