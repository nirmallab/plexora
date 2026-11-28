// Prepare data, as a step of the notebook: the way into the guided setup
// before it has run (scimapSetup.js holds the setup itself), and afterwards
// the working AnnData and Scimap Pro's own answer to how it reads it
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

    function manager(cell, ctx) {
        const context = ctx.nb.context;
        const what = context.kind === "dataset" ? context.projects.length + " projects in " + context.name : context.name;
        return h("div.sm-prep-continue", null,
            h("span.sm-prep-continue-icon", null, icon("table")),
            h("div.sm-prep-continue-text", null,
                h("strong", null, "Not prepared yet"),
                h("span", null, what + " · the setup keeps your answers")),
            button("Continue setup", { kind: "primary", icon: "chevR", onclick: () => ctx.openSetup() }));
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

    function samplesBlock(cell, ctx, data, reload) {
        const local = ctx.local(cell.id);
        const waits = (ctx.status && ctx.status.needs && ctx.status.needs.metadata) || "";
        const table = local.samples && local.samplesStamp === data.stamp ? local.samples
            : (local.samples = JSON.parse(JSON.stringify(data.samples || { columns: [], rows: {} })));
        local.samplesStamp = data.stamp;
        const images = data.images || [];
        let timer = null;
        const save = () => {
            clearTimeout(timer);
            timer = setTimeout(async () => {
                try {
                    const a = await API.saveSamples(ctx.nb.id, table);
                    local.data.samples = a.samples;
                    local.data.match = a.match;
                    ctx.adopt(a.view);
                    paintMatch(a.match);
                } catch (err) { ctx.toast(err.message); }
            }, 500);
        };
        const cols = table.columns || [];
        const template = "minmax(0, 1.3fr) " + cols.map(() => "minmax(0, 1fr)").join(" ") + " 36px";
        const sheet = h("div.sm-meta");
        const headRow = h("div.sm-meta-row.is-head", { style: { gridTemplateColumns: template } },
            h("span.sm-meta-key", null, h("code", null, "imageid"), icon("key2", "xs")));
        cols.forEach((c, i) => {
            const name = h("input.sm-meta-col", { value: c, "aria-label": "Column name", spellcheck: "false" });
            name.addEventListener("change", () => {
                const next = name.value.trim();
                if (!next) {
                    // An emptied name removes the column.
                    table.columns.splice(i, 1);
                    Object.values(table.rows).forEach((v) => { delete v[c]; });
                } else if (next !== c && !table.columns.includes(next)) {
                    table.columns[i] = next;
                    Object.values(table.rows).forEach((v) => { v[next] = v[c]; delete v[c]; });
                }
                save();
                reload(local.data);
            });
            headRow.append(name);
        });
        headRow.append(h("button.sm-meta-add", { type: "button", "aria-label": "Add a column", title: "Add a column",
            onclick: () => {
                let i = (table.columns || []).length + 1;
                while ((table.columns || []).includes("column_" + i)) i += 1;
                table.columns = (table.columns || []).concat(["column_" + i]);
                reload(local.data);
                setTimeout(() => { const all = document.querySelectorAll(".sm-meta-col"); if (all.length) { all[all.length - 1].focus(); all[all.length - 1].select(); } }, 0);
            } }, icon("plus", "xs")));
        sheet.append(headRow);
        images.forEach((image) => {
            const r = h("div.sm-meta-row", { style: { gridTemplateColumns: template } }, h("span.sm-meta-image", null, image));
            cols.forEach((c) => {
                const value = ((table.rows || {})[image] || {})[c] || "";
                const input = h("input.sm-meta-cell", { value, placeholder: "—", "aria-label": c + " for " + image });
                input.addEventListener("input", () => {
                    table.rows = table.rows || {};
                    table.rows[image] = table.rows[image] || {};
                    table.rows[image][c] = input.value;
                    save();
                });
                r.append(input);
            });
            r.append(h("span.sm-meta-end"));
            sheet.append(r);
        });
        const match = h("span.sm-meta-match");
        const paintMatch = (m) => {
            match.innerHTML = "";
            const filled = Object.values(table.rows || {}).some((v) => Object.values(v || {}).some((x) => String(x || "").trim()));
            if (!cols.length || !filled) return;
            const ok = m && m.matched === m.images;
            match.className = "sm-meta-match" + (ok ? " is-ok" : " is-warn");
            match.append(icon(ok ? "check" : "warning", "xs"), (m ? m.matched : 0) + " of " + (m ? m.images : images.length) + " images matched");
            if (m && m.unknown && m.unknown.length) match.append(h("span.sm-muted", null, " · " + m.unknown.length + " not in the data"));
        };
        paintMatch(data.match);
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
        return h("div.sm-prep-stack", null,
            cols.length ? sheet : h("div.sm-meta-empty", null,
                h("span", null, "No sample metadata yet."),
                h("button.sm-btn-link", { type: "button", onclick: () => { table.columns = ["patient"]; reload(local.data); } }, "Add a column")),
            h("div.sm-prep-inline", null,
                button("Import CSV or Excel…", { icon: "upload", class: "sm-btn-sm", onclick: () => file.click() }), file,
                match, cols.length ? h("span.sm-adv-note", null, "An empty cell stays empty in the data.") : null),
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
        return h("div.sm-prep-stack.is-tight", null,
            h("div.sm-prep-inline", { style: { maxWidth: "600px" } },
                h("label.sm-path-field", { style: { flex: "1" } }, icon("folder"), field),
                button("Browse…", { onclick: () => ctx.browseFolder(cell.id, data.results_dir) })),
            h("span.sm-adv-note", null, (isDefault ? (shared ? "Beside the data, in the folder the tables share. " : "Beside the data, in the table's folder. ")
                : "") + "The working file, every step's results and their history go here."));
    }

    // -- done: the working file and how Scimap Pro reads it ----------------------

    function done(cell, ctx) {
        const w = ctx.work;
        const run = cell.run || {};
        const made = run.working || {};
        const reading = w.reading || made.reading;
        const facts = h("div.sm-kv.is-wide");
        const add = (k, ...v) => facts.append(h("span.sm-kv-k", null, k), h("span", null, ...v));
        add("File", h("span.sm-mono-text", null, tildePath(w.path)));
        add("Images", (w.images || []).join(", "));
        const meta = w.metadata || made.metadata || [];
        if (meta.length) add("Sample metadata", meta.join(", ") + ", on all " + n(w.n_cells) + " cells");
        if ((w.markers_dropped || []).length) add("Left out when joining", w.markers_dropped.join(", "));
        if (w.sample) add("Cells", n(w.n_cells) + " (a random sample; seed 0)");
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
        const foot = window.ScimapSettings ? h("div.sm-prep-foot", null,
            h("span.sm-prep-foot-note", null, "Positions, image matching and unmeasured values can change without preparing again."),
            button("Edit data settings", { icon: "sliders", class: "sm-btn-sm", onclick: () => window.ScimapSettings.open(ws, {}) })) : null;
        return h("div.sm-prep-done", null, facts, checks, reading ? readingCard(cell, ctx, reading) : null, foot);
    }

    function readingCard(cell, ctx, r) {
        if (r.error) {
            return h("div.sm-reading", null, h("div.sm-reading-head", null, h("span.sm-reading-title", null, "How Scimap Pro reads this data")),
                h("p.sm-reading-text", null, "Scimap Pro could not be asked: " + r.error));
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
                h("span.sm-reading-title", null, "How Scimap Pro reads this data"),
                h("span.sm-reading-mode", null, icon(r.mode === "stream" ? "layers" : "chip", "xs"), r.title),
                h("span.sm-spacer"),
                h("a.sm-adv-docs", { href: r.docs, target: "_blank", rel: "noopener" }, "io.init reference", icon("external", "xs"))),
            h("p.sm-reading-text", null, r.sentence),
            kv,
            h("div.sm-reading-foot", null, h("span", null, "Every step uses this decision."),
                h("label.sm-prep-inline", null, "Memory", select),
                h("span", null, r.licensed_streaming ? "Changing it asks Scimap Pro again; nothing reruns."
                    : "Streaming from disk is part of a license; changing it asks Scimap Pro again.")));
    }

    function subtitle(ctx) {
        const w = ctx.work;
        if (!w.exists) return "";
        const parts = [];
        const sources = w.sources || [];
        if (sources.length > 1) parts.push(sources.length + " projects joined");
        parts.push(n(w.n_cells) + " cells", (w.markers || []).length + " markers");
        const reading = w.reading;
        if (reading && reading.mode) parts.push(reading.mode === "stream" ? "streamed from disk" : "in memory");
        return parts.join(" · ");
    }

    return { manager, done, subtitle, samplesBlock, folderBlock, addProjectsPopover };
})();
