// Prepare data, as a step of the notebook: the way into the guided setup
// before it has run (scimapSetup.js holds the setup itself), and afterwards
// the working AnnData and SCIMAP Pro's own answer to how it reads it
// (io.init). The samples sheet, the results folder and the add-projects
// popover are drawn here and used by the setup.
window.ScimapPrepare = (function () {
    "use strict";
    const { h, icon, button, n, tildePath } = window.ScimapDom;
    const API = window.ScimapApi;

    // -- configure: the way back into the setup ------------------------------
    //
    // The choices themselves live in the guided setup (scimapSetup.js), a page
    // of its own; the step shows where that stands and opens it.

    /** [body, footer]: where the setup stands, then the step's footer, whose primary opens the setup. Never
     *  skipped (every step reads what it makes). */
    function manager(cell, ctx) {
        const context = ctx.nb.context;
        const what = context.kind === "dataset" ? context.projects.length + " projects in " + context.name : context.name;
        const C = window.ScimapCells;
        return [h("div.sm-prep-continue", null,
            h("span.sm-prep-continue-icon", null, icon("table")),
            h("div.sm-prep-continue-text", null,
                h("strong", null, "Not prepared yet"),
                h("span", null, what + " · the setup keeps your answers"))),
        C.stepBar(cell, ctx, { primary: C.opensButton("Prepare data", () => ctx.openSetup()), skip: false })];
    }

    // The search popover that adds Plexora projects to the notebook's data.
    function addProjectsPopover(anchor, ctx, data, done) {
        const picked = new Set();
        const pop = h("div.sm-pop.sm-addp", { role: "menu", "aria-label": "Add projects" });
        const search = h("input", { placeholder: "Search projects", "aria-label": "Search projects" });
        const list = h("div.sm-addp-list");
        const foot = h("div.sm-addp-foot");
        const paint = () => {
            list.innerHTML = "";
            const q = search.value.trim().toLowerCase();
            data.available.filter((p) => !q || p.project.toLowerCase().includes(q)).forEach((p) => {
                const box = h("input.sm-check", { type: "checkbox", checked: picked.has(p.project) || null, disabled: !p.has_table || null });
                box.addEventListener("change", () => { if (box.checked) picked.add(p.project); else picked.delete(p.project); paintFoot(); });
                list.append(h("label.sm-addp-item" + (p.has_table ? "" : ".is-off"), null, box,
                    h("span.sm-addp-name", null, p.project), h("span.sm-spacer"),
                    h("span.sm-muted", null, p.has_table ? (p.cells !== null && p.cells !== undefined ? n(p.cells) + " cells" : p.type || "") : "No cell table")));
            });
            if (!list.childNodes.length) list.append(h("span.sm-addp-empty", null, data.available.length ? "No project matches." : "Every project is already here."));
        };
        const paintFoot = () => {
            foot.innerHTML = "";
            const count = picked.size;
            const where = data.context.kind === "dataset" ? "join " + data.context.name
                : "makes a dataset with " + data.context.name;
            foot.append(h("span.sm-adv-note", null, count ? count + " selected · " + (count === 1 ? "it " : count === 2 ? "both " : "they ") + where : "Choose projects to add"),
                h("span.sm-spacer"),
                button(count ? "Add " + count + (count === 1 ? " project" : " projects") : "Add", { kind: "primary", class: "sm-btn-sm", disabled: !count || null,
                    onclick: async () => {
                        close();
                        try {
                            const a = await API.editData(ctx.nb.id, { add: Array.from(picked) });
                            ctx.adopt(a.view);
                            done(a.data);
                            ctx.toast(count === 1 ? "Added " + Array.from(picked)[0] + "." : "Added " + count + " projects.");
                        } catch (err) { ctx.toast(err.message); }
                    } }));
        };
        search.addEventListener("input", paint);
        pop.append(h("label.sm-addp-search", null, icon("search", "xs"), search), list, h("div.sm-rule-line"), foot);
        const close = ctx.popover(anchor, pop);
        paint();
        paintFoot();
        setTimeout(() => search.focus(), 0);
    }

    // -- samples and the results folder (drawn by the setup) ----------------------

    /** The samples sheet's columns, each as wide as what it holds: past the page's width the sheet scrolls sideways,
     *  its image names and headings standing still. Never narrower than what it shows, never one long value's width. */
    function sheetGrid(images, table) {
        const wide = (texts, around, least) => Math.min(280, Math.max(least, Math.ceil(7.4 * Math.max(0, ...texts.map((t) => String(t || "").length))) + around));
        const rows = Object.values(table.rows || {});
        const widths = table.columns.map((c) => Math.max(wide([c], 40, 104), wide(rows.map((v) => (v || {})[c]), 24, 104)));
        const image = wide([...images, "Image imageid"], 28, 132);
        return { gridTemplateColumns: "minmax(" + image + "px, 1.3fr) " + widths.map((w) => "minmax(" + w + "px, 1fr)").join(" ") + " 96px",
            minWidth: image + widths.reduce((a, b) => a + b, 0) + 96 + "px" };
    }

    /**
     * The sample sheet: one row per image, the columns the person adds.
     *
     * Owner, 2026-12-17: Enter moves down a row (Shift+Enter up), as in a spreadsheet; a column has its own
     * remove button; nothing a save or a record change brings redraws the sheet under the cell being edited.
     * So every edit redraws only the sheet (`paint`), in place, and puts the focus back where it was; the
     * setup's own repaint waits while a field here has the focus (Setup.refresh).
     */
    function samplesBlock(cell, ctx, data, reload, onSheet) {
        const local = ctx.local(cell.id);
        const waits = (ctx.status && ctx.status.needs && ctx.status.needs.metadata) || "";
        // Keep what is being typed: a fresh copy from the server only when nothing here is waiting to be saved.
        const pending = local.samplesTimer || local.samplesSaving;
        const table = local.samples && (local.samplesStamp === data.stamp || pending) ? local.samples
            : (local.samples = JSON.parse(JSON.stringify(data.samples || { columns: [], rows: {} })));
        local.samplesStamp = data.stamp;
        table.columns = table.columns || [];
        table.rows = table.rows || {};
        const images = data.images || [];
        const save = (now) => {
            clearTimeout(local.samplesTimer);
            const go = async () => {
                local.samplesTimer = null;
                local.samplesSaving = true;
                try {
                    const a = await API.saveSamples(ctx.nb.id, table);
                    local.data.samples = a.samples;
                    local.data.match = a.match;
                    ctx.adopt(a.view);
                    paintMatch(a.match);
                } catch (err) { ctx.toast(err.message); }
                finally { local.samplesSaving = false; }
            };
            if (now) go(); else local.samplesTimer = setTimeout(go, 500);
        };
        const sheet = h("div.sm-meta", { role: "grid", "aria-label": "Sample details" });
        const where = () => {
            const a = document.activeElement;
            if (!a || !sheet.contains(a)) return null;
            return { r: a.dataset.r, c: a.dataset.c, head: a.classList.contains("sm-meta-col"),
                start: a.selectionStart, end: a.selectionEnd };
        };
        const focusAt = (r, c, select) => {
            const node = sheet.querySelector(r === "head" ? '.sm-meta-col[data-c="' + c + '"]'
                : '.sm-meta-cell[data-r="' + r + '"][data-c="' + c + '"]');
            if (!node) return false;
            node.focus();
            if (select) node.select();
            return true;
        };
        const renameColumn = (i, value) => {
            const c = table.columns[i];
            const next = String(value || "").trim();
            if (!next) { removeColumn(i, true); return; }
            if (next === c || table.columns.includes(next)) { paint(); return; }
            table.columns[i] = next;
            Object.values(table.rows).forEach((v) => { if (v && c in v) { v[next] = v[c]; delete v[c]; } });
            save(true);
            paint();
        };
        const removeColumn = (i, quiet) => {
            const c = table.columns[i];
            if (c === undefined) return;
            const kept = {};
            Object.entries(table.rows).forEach(([image, v]) => { if (v && c in v) { kept[image] = v[c]; delete v[c]; } });
            table.columns.splice(i, 1);
            save(true);
            paint();
            if (!quiet) {
                ctx.toast("Removed the column " + c + ".", { label: "Undo", run: () => {
                    table.columns.splice(Math.min(i, table.columns.length), 0, c);
                    Object.entries(kept).forEach(([image, value]) => { (table.rows[image] = table.rows[image] || {})[c] = value; });
                    save(true);
                    paint();
                } });
            }
        };
        const addColumn = () => {
            let i = table.columns.length + 1;
            while (table.columns.includes("column_" + i)) i += 1;
            table.columns.push("column_" + i);
            save(true);
            paint();
            focusAt("head", table.columns.length - 1, true);
        };
        const move = (input, step) => {
            const r = Number(input.dataset.r) + step;
            if (r < 0 || r >= images.length) { input.select(); return; }
            focusAt(r, input.dataset.c, true);
        };
        function paint() {
            const at = where();
            const cols = table.columns;
            const grid = sheetGrid(images, table);
            const headRow = h("div.sm-meta-row.is-head", { role: "row", style: grid },
                h("span.sm-meta-key", { role: "columnheader" }, h("span", null, "Image"), h("code", null, "imageid")));
            cols.forEach((c, i) => {
                const name = h("input.sm-meta-col", { value: c, "aria-label": "Column name", spellcheck: "false", "data-c": String(i) });
                name.addEventListener("keydown", (e) => {
                    if (e.key === "Enter") { e.preventDefault(); renameColumn(i, name.value); focusAt(0, i, true); }
                    else if (e.key === "Escape") { e.preventDefault(); name.value = c; name.blur(); }
                    else if (e.key === "ArrowDown") { e.preventDefault(); renameColumn(i, name.value); focusAt(0, i, true); }
                });
                // A name changed by clicking into a cell: rename once that cell has the focus, so the redraw puts it
                // back there (renamed at once, the redraw dropped the clicked cell and what was typed next was lost).
                name.addEventListener("change", () => { const value = name.value; setTimeout(() => renameColumn(i, value), 0); });
                headRow.append(h("span.sm-meta-colhead", { role: "columnheader" }, name,
                    h("button.sm-meta-remove", { type: "button", "aria-label": "Remove the column " + c, title: "Remove the column",
                        onclick: () => removeColumn(i) }, icon("x", "xs"))));
            });
            headRow.append(h("span.sm-meta-addcell", null, h("button.sm-meta-add", { type: "button", "aria-label": "Add a column",
                title: "Add a column", onclick: addColumn }, icon("plus", "xs"), h("span", null, "Column"))));
            const body = images.map((image, r) => {
                const row = h("div.sm-meta-row", { role: "row", style: grid },
                    h("span.sm-meta-image", { role: "rowheader", title: image }, image));
                cols.forEach((c, i) => {
                    const value = ((table.rows || {})[image] || {})[c] || "";
                    const input = h("input.sm-meta-cell", { value, placeholder: "—", "aria-label": c + " for " + image,
                        spellcheck: "false", "data-r": String(r), "data-c": String(i) });
                    input.addEventListener("focus", () => { input.dataset.was = input.value; });
                    input.addEventListener("input", () => {
                        table.rows[image] = table.rows[image] || {};
                        table.rows[image][c] = input.value;
                        save();
                    });
                    input.addEventListener("keydown", (e) => {
                        if (e.altKey || e.metaKey || e.ctrlKey) return;
                        if (e.key === "Enter" || e.key === "ArrowDown" || e.key === "ArrowUp") {
                            // Never the setup's Enter (Next): in the sheet it moves between rows.
                            e.preventDefault();
                            e.stopPropagation();
                            move(input, e.key === "ArrowUp" || (e.key === "Enter" && e.shiftKey) ? -1 : 1);
                        } else if (e.key === "Escape") {
                            e.preventDefault();
                            e.stopPropagation();
                            if (input.value !== input.dataset.was) {
                                input.value = input.dataset.was || "";
                                input.dispatchEvent(new Event("input"));
                            } else input.blur();
                        }
                    });
                    row.append(input);
                });
                row.append(h("span.sm-meta-end"));
                return row;
            });
            sheet.replaceChildren(headRow, ...body);
            empty.hidden = cols.length > 0;
            sheet.hidden = cols.length === 0;
            note.hidden = cols.length === 0;
            if (at) {
                if (at.head) focusAt("head", at.c);
                else focusAt(at.r, at.c);
                const now = document.activeElement;
                if (now && sheet.contains(now) && at.start !== null && at.start !== undefined) {
                    try { now.setSelectionRange(at.start, at.end); } catch (_) { /* not a text field */ }
                }
            }
            paintMatch(local.data && local.data.match);
        }
        const match = h("span.sm-meta-match");
        const paintMatch = (m) => {
            if (onSheet) onSheet(table, m || null);
            match.innerHTML = "";
            match.className = "sm-meta-match";
            const filled = Object.values(table.rows || {}).some((v) => Object.values(v || {}).some((x) => String(x || "").trim()));
            if (!table.columns.length || !filled) return;
            const ok = m && m.matched === m.images;
            match.className = "sm-meta-match" + (ok ? " is-ok" : " is-warn");
            match.append(icon(ok ? "check" : "warning", "xs"), (m ? m.matched : 0) + " of " + (m ? m.images : images.length) + " images matched");
            if (m && m.unknown && m.unknown.length) match.append(h("span.sm-muted", null, " · " + m.unknown.length + " not in the data"));
        };
        const file = h("input", { type: "file", accept: ".csv,.tsv,.txt,.xlsx,.xls", hidden: true });
        file.addEventListener("change", async () => {
            const chosen = file.files && file.files[0];
            if (!chosen) return;
            try {
                const a = await API.importSamples(ctx.nb.id, chosen);
                local.samples = a.samples;
                Object.assign(table, a.samples);
                const b = await API.saveSamples(ctx.nb.id, a.samples);
                local.data.samples = b.samples;
                local.data.match = b.match;
                ctx.adopt(b.view);
                reload(local.data);
                ctx.toast("Read " + a.samples.columns.length + (a.samples.columns.length === 1 ? " column" : " columns") + " from " + chosen.name + ".");
            } catch (err) { ctx.toast(err.message); }
        });
        const empty = h("div.sm-meta-empty", null,
            h("span", null, "No sample details yet."),
            h("button.sm-btn-link", { type: "button", onclick: () => {
                table.columns = ["patient"];
                save(true);
                paint();
                focusAt("head", 0, true);
            } }, "Add a column"));
        const note = h("span.sm-adv-note", null, "Enter moves down a row. An empty cell stays empty in the data.");
        paint();
        paintMatch(data.match);
        return h("div.sm-prep-stack", null,
            // Above the sheet: under it, a cohort of 43 images hid the way to fill it.
            h("div.sm-prep-inline", null,
                button("Import CSV or Excel…", { icon: "upload", class: "sm-btn-sm", onclick: () => file.click() }), file,
                match, note),
            empty, sheet,
            h("span.sm-adv-note", null, "Matched to the cells by ", h("code", null, "imageid"), ". Kept once, with the " +
                (data.context.kind === "dataset" ? "dataset" : "project") + " in Plexora; each column is written to every cell of its image when the data is prepared."),
            waits ? h("span.sm-adv-note.is-warn", null, icon("warning", "xs"), " Saved with the " +
                (data.context.kind === "dataset" ? "dataset" : "project") + ". " + waits) : null);
    }

    function folderBlock(cell, ctx, data) {
        const field = h("input", { "aria-label": "Results folder", value: tildePath(data.results_dir), spellcheck: "false" });
        field.addEventListener("change", () => ctx.setResultsDir(cell.id, field.value));
        const shared = data.context.kind === "dataset" && data.rows.length > 1;
        const isDefault = data.results_dir === data.default_results_dir;
        // A settings row like the setup's others: what it is on the left, the path across the row below.
        return window.ScimapKit.row({ icon: "folder", title: "Results folder", className: "is-folder",
            desc: "The working file, every step's results and their history go here." +
                (isDefault ? (shared ? " Beside the data, in the folder the tables share." : " Beside the data, in the table's folder.") : ""),
            below: h("div.sm-setup-folder", null,
                h("label.sm-path-field", null, icon("folder"), field),
                h("button.sm-btn", { type: "button", onclick: () => ctx.browseFolder(cell.id, data.results_dir) }, h("span", null, "Browse…"))) });
    }

    // -- done: the working file and how SCIMAP Pro reads it ----------------------

    function done(cell, ctx) {
        const w = ctx.work;
        const run = cell.run || {};
        const made = run.working || {};
        const reading = w.reading || made.reading;
        // What the software worked out is one card, confirmed once
        // (dataCard); the file and what was left out stay below it.
        const facts = h("div.sm-kv.is-wide");
        const add = (k, ...v) => facts.append(h("span.sm-kv-k", null, k), h("span", null, ...v));
        add("File", h("span.sm-mono-text", null, tildePath(w.path)));
        if ((w.images || []).length > 1) add("Images", (w.images || []).join(", "));
        const meta = w.metadata || made.metadata || [];
        if (meta.length) add("Sample metadata", meta.join(", ") + ", on all " + n(w.n_cells) + " cells");
        if (w.sample) add("Sample", "a random sample of the cells, seed 0");
        const left = w.left_out || {};
        if (left.cells) {
            add("Left out", n(left.cells) + (left.cells === 1 ? " cell" : " cells") + " with unmeasured values; new steps start on Measured cells. Nothing is deleted.");
        }
        // Prepare's checks of the data it made, with their fixes in place,
        // and the way to change what it decided without preparing again.
        const ws = window.__scimap;
        const checks = ctx.view.checks && window.ScimapChecks ? window.ScimapChecks.panel(ws, ctx.view.checks, {
            prepared: true, compact: true,
            ready: { title: "No problems found", text: ctx.view.checks.deep ? "Every check of the prepared data passed." : "" },
            onSetup: (step) => ctx.openSetup(step),
            onChanged: () => ctx.rerender(cell.id),
        }) : null;
        // The step's footer: the way to change what it decided without preparing again, a quiet action.
        let edit = null;
        if (window.ScimapSettings) {
            edit = button("Edit data settings", { kind: "quiet", icon: "sliders", onclick: () => window.ScimapSettings.open(ws, {}) });
            edit.setAttribute("data-tooltip", "Positions, image matching and unmeasured values, without preparing again");
        }
        // The sample details sheet stays reachable once the data is prepared (owner, 2026-12-22): the same
        // way in as Compare groups' "Add sample details" fix, the setup's Data step with the sheet open.
        const samples = button("Sample details", { kind: "quiet", icon: "list", onclick: () => ctx.openSetup("samples") });
        samples.setAttribute("data-tooltip", "Condition, patient or any detail per image, without preparing again");
        const card = ctx.view.data_card ? dataCard(cell, ctx, ctx.view.data_card) : null;
        return [h("div.sm-prep-done", null, card, facts, checks, reading ? readingCard(cell, ctx, reading) : null),
            window.ScimapCells.stepBar(cell, ctx, { quiet: [samples].concat(edit ? [edit] : []), next: false, skip: false })];
    }

    // -- "Here is your data" (server/datacard.py, mock-up M8) ----------------
    //
    // One row per fact, pre-filled from SCIMAP Pro's reader record and a
    // spacing check on every cell. A row the software is unsure of says
    // "Check this" and opens with a picture; nothing is refused. One button
    // confirms the whole card.

    const dcOpen = {};

    function dataCard(cell, ctx, card) {
        const id = ctx.nb.id;
        const open = dcOpen[id] || (dcOpen[id] = {});
        const send = async (body, node) => {
            if (node) node.disabled = true;
            try {
                const a = await API.dataCard(id, body);
                ctx.adopt(a.view);
                ctx.rerender(cell.id);
            } catch (err) { ctx.toast(err.message); if (node) node.disabled = false; }
        };
        const grid = h("div.sm-dc-grid", { role: "list" });
        card.rows.forEach((r) => {
            const check = r.state === "check";
            if (check && open[r.key] === undefined && r.key === "positions") open[r.key] = true;
            const act = r.action;
            let edit = h("span");
            if (act) {
                const folds = act.kind === "show" || act.kind === "unit";
                const label = folds ? (open[r.key] ? "Close" : act.label) : act.label;
                edit = h("button.sm-dc-edit", { type: "button", "aria-expanded": folds ? String(!!open[r.key]) : null,
                    onclick: (e) => {
                        if (folds) { open[r.key] = !open[r.key]; ctx.rerender(cell.id); }
                        else if (act.kind === "adopt") send({ action: "adopt" }, e.currentTarget);
                        else if (act.kind === "unadopt") send({ action: "unadopt" }, e.currentTarget);
                        else if (act.kind === "samples") ctx.openSetup("samples");
                        // Tissue pieces are a step of the setup (scimapSetup.js stepPieces).
                        else if (act.kind === "pieces") ctx.openSetup("pieces");
                        else if (act.kind === "setup") ctx.openSetup(act.step);
                        // WP29 (INTERPRETATION-R5-03): control probes still in the matrix are set aside by
                        // preparing again, with today's readers.
                        else if (act.kind === "prepare_again") { e.currentTarget.disabled = true; ctx.run(cell.id); }
                        // Markers with one value in every cell: left out (kept as metadata), then prepared again.
                        else if (act.kind === "leave_out") {
                            const node = e.currentTarget;
                            node.disabled = true;
                            API.dataCard(id, { action: "leave_out", markers: act.markers })
                                .then((a) => { ctx.adopt(a.view); ctx.run(cell.id); })
                                .catch((err) => { ctx.toast(err.message); node.disabled = false; });
                        }
                    } }, label);
            }
            // D12: an image with no pixel size is asked for once, on the positions row.
            const ask = r.ask ? h("span.sm-dc-ask", null, r.ask.text + " ",
                h("button.sm-ui-link", { type: "button", onclick: () => ctx.openSetup("columns") }, "Set pixel size")) : null;
            grid.append(h("div.sm-dc-row" + (check ? ".is-check" : ""), { role: "listitem" },
                h("span.sm-dc-k", null, r.label),
                h("span.sm-dc-v", null, h("strong", null, r.value),
                    r.note ? h("small", null, " · " + r.note) : null,
                    check ? h("span.sm-dc-flag", null, icon("warning", "xs"), "Check this") : null, ask),
                edit));
            if (open[r.key] && r.key === "positions") grid.append(unitPicker(card.positions, (unit, node) => send({ action: "unit", unit }, node)));
            // Any row's lists (Features, Reading): sentences one per line, names in a run.
            if (open[r.key] && (r.lists || []).length) grid.append(h("div.sm-dc-more", null, (r.lists || []).map((l) =>
                h("div.sm-dc-list", null, h("span.sm-dc-list-t", null, l.title + " (" + l.names.length + ")"),
                    r.key === "reading" ? h("ul.sm-dc-notes", null, l.names.map((x) => h("li", null, x)))
                        : h("span.sm-dc-names", null, l.names.join(", "))))));
        });
        const head = h("div.sm-dc-head", null, h("strong", null, "Here is your data"),
            card.checks ? h("span.sm-dc-meta", null, card.checks === 1 ? "1 thing to check" : card.checks + " things to check") : null,
            h("span.sm-spacer"),
            // Asked until another step has used the data; after that there is nothing left to agree to.
            card.confirmed ? h("span.sm-dc-done", null, icon("check", "xs"), "Confirmed")
                : (ctx.nb.cells || []).some((c) => c.id !== cell.id && c.state === "done") ? null : button("Looks right", { kind: "primary", class: "sm-btn-sm", onclick: (e) => send({ action: "confirm" }, e.currentTarget) }));
        return h("section.sm-dc" + (card.confirmed ? ".is-confirmed" : ""), { "aria-label": "Here is your data" }, head, grid);
    }

    /** The two ways to read the positions, each drawn: the cells nearest the
     *  middle of the largest image, every cell a 10 µm disc, with a 10 µm bar.
     *  At the right unit the discs sit side by side, like cells. */
    function unitPicker(p, choose) {
        const readings = (p.readings || []).length ? p.readings : [{ unit: "um", microns_per_unit: 1, spacing_um: p.spacing }];
        if (!readings.some((r) => r.unit === "px")) readings.push({ unit: "px", microns_per_unit: p.pixel_size || null, spacing_um: null });
        const words = { um: "Micrometers", px: "Pixels" };
        const box = h("div.sm-dc-more.sm-dc-units");
        box.append(h("p.sm-dc-why", null, p.picture ? "Each cell is drawn as a 10 µm disc. Pick the drawing where they look cell-sized."
            : "The unit every radius and distance is entered in."));
        const row = h("div.sm-dc-readings");
        readings.forEach((r) => {
            const current = r.unit === p.unit;
            const um = r.spacing_um;
            const note = um == null ? "no pixel size to draw them with" : "cells " + (um < 100 ? um.toPrecision(2) : Math.round(um)) + " µm apart"
                + (r.unit === "px" && r.microns_per_unit ? " at " + r.microns_per_unit + " µm/px" : "");
            row.append(h("div.sm-dc-reading" + (current ? ".is-current" : "") + (p.suggest === r.unit ? ".is-suggested" : ""), null,
                p.picture && r.microns_per_unit ? cellsDrawing(p.picture, r.microns_per_unit) : null,
                h("div.sm-dc-reading-t", null, h("strong", null, words[r.unit]), h("small", null, note)),
                current ? h("span.sm-dc-reading-now", null, "In use")
                    : button("Use " + words[r.unit].toLowerCase(), { class: "sm-btn-sm", onclick: (e) => choose(r.unit, e.currentTarget) })));
        });
        box.append(row);
        return box;
    }

    function cellsDrawing(pic, mpu) {
        const NS = "http://www.w3.org/2000/svg";
        const xs = pic.x, ys = pic.y;
        const w = Math.max(...xs) || 1, ht = Math.max(...ys) || 1;
        const r = 5 / mpu;
        const bar = 10 / mpu;
        const pad = Math.max(r, w * 0.04);
        const svg = document.createElementNS(NS, "svg");
        svg.setAttribute("viewBox", [-pad, -pad, w + 2 * pad, ht + 2 * pad + ht * 0.12].join(" "));
        svg.setAttribute("class", "sm-dc-cells");
        svg.setAttribute("role", "img");
        svg.setAttribute("aria-label", "Cells drawn as 10 µm discs");
        xs.forEach((x, i) => {
            const c = document.createElementNS(NS, "circle");
            c.setAttribute("cx", x); c.setAttribute("cy", ys[i]); c.setAttribute("r", r);
            svg.append(c);
        });
        const y = ht + pad * 0.4 + ht * 0.08;
        const line = document.createElementNS(NS, "line");
        line.setAttribute("x1", 0); line.setAttribute("x2", Math.min(bar, w));
        line.setAttribute("y1", y); line.setAttribute("y2", y);
        line.setAttribute("class", "sm-dc-bar");
        svg.append(line);
        const label = h("span.sm-dc-bar-label", null, bar > w ? "10 µm is wider than this view" : "10 µm");
        return h("div.sm-dc-drawing", null, svg, label);
    }

    function readingCard(cell, ctx, r) {
        if (r.error) {
            return h("div.sm-reading", null, h("div.sm-reading-head", null, h("span.sm-reading-title", null, "How SCIMAP Pro reads this data")),
                h("p.sm-reading-text", null, "SCIMAP Pro could not be asked: " + r.error));
        }
        const memory = ctx.nb.memory || "auto";
        const select = h("select", { "aria-label": "Memory" },
            [["auto", "Automatic"], ["memory", "In memory"], ["stream", "Streamed from disk"]].map(([v, t]) =>
                h("option", { value: v, selected: v === memory || null, disabled: (v === "stream" && !r.licensed_streaming) || null }, t)));
        select.addEventListener("change", async () => {
            select.disabled = true;
            try {
                const a = await API.reading(ctx.nb.id, select.value);
                ctx.adopt(a.view);
                ctx.rerender(cell.id);
            } catch (err) { ctx.toast(err.message); select.disabled = false; }
        });
        const kv = h("div.sm-kv.is-small");
        const add = (k, v) => { if (v) kv.append(h("span.sm-kv-k", null, k), h("span", null, v)); };
        add("Machine", r.machine);
        add("Memory budget", r.budget);
        add("Dataset", r.dataset);
        add("Loading it costs", r.cost);
        add("Faster with", r.faster);
        add("Software", r.software);
        return h("div.sm-reading", null,
            h("div.sm-reading-head", null,
                h("span.sm-reading-title", null, "How SCIMAP Pro reads this data"),
                h("span.sm-reading-mode", null, icon(r.mode === "stream" ? "layers" : "chip", "xs"), r.title),
                h("span.sm-spacer"),
                h("a.sm-adv-docs", { href: r.docs, target: "_blank", rel: "noopener" }, "io.init reference", icon("external", "xs"))),
            h("p.sm-reading-text", null, r.sentence),
            kv,
            h("div.sm-reading-foot", null, h("span", null, "Every step uses this decision."),
                h("label.sm-prep-inline", null, "Memory", select),
                h("span", null, r.licensed_streaming ? "Changing it asks SCIMAP Pro again; nothing reruns."
                    : "Streaming from disk is part of a license; changing it asks SCIMAP Pro again.")));
    }

    function subtitle(ctx) {
        const w = ctx.work;
        if (!w.exists) return "";
        const parts = [];
        const sources = w.sources || [];
        if (sources.length > 1) parts.push(sources.length + " projects joined");
        const st = String(((ctx.view || {}).data_type || {}).mode || "").startsWith("st-");
        parts.push(n(w.n_cells) + " cells", (w.markers || []).length + (st ? " gene" : " marker") + ((w.markers || []).length === 1 ? "" : "s"));
        const reading = w.reading;
        if (reading && reading.mode) parts.push(reading.mode === "stream" ? "streamed from disk" : "in memory");
        return parts.join(" · ");
    }

    return { manager, done, subtitle, samplesBlock, sheetGrid, folderBlock, addProjectsPopover };
})();
