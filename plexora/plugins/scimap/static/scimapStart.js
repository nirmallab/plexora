/* The start page: no project or dataset open.
 *
 * One way in for a new cell table, shaped like Plexora's home card: a path
 * box and Browse. What the path is gets read before anything is made
 * (`/api/tables/inspect`): one table becomes a project; a folder, or a drop,
 * of several becomes a dataset with a project per table; an image or a
 * vendor run goes to Plexora's own Import dialog. Nothing is created until
 * the button under "Found" is pressed.
 *
 * A browser cannot hand a page the path of a dropped file, so dropping is
 * the desktop app's alone (browsePicker.js attachDropTarget); the page does
 * not mention it anywhere else.
 *
 * Below the card: projects and datasets already in Plexora, and the three
 * most recent notebooks, with the rest under "All notebooks". */
window.ScimapStart = (function () {
    "use strict";

    const { h, icon, button, n, bytes } = window.ScimapDom;
    const API = window.ScimapApi;
    const RECENT = 3;
    const FORMATS = { csv: "CSV", tsv: "TSV", txt: "Text", parquet: "Parquet", h5ad: "AnnData", zarr: "SpatialData" };

    const desktop = () => Boolean(window.PlexoraDesktop) && typeof attachDropTarget === "function";
    const baseName = (path) => String(path || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop();
    const parentName = (path) => baseName(String(path || "").replace(/[\\/]+$/, "").replace(/[\\/][^\\/]*$/, ""));

    function render(ws) {
        ws.clear();
        const page = new StartPage(ws);
        ws.root.append(ws.header("none"), h("div.sm-state-page.sm-start-page", null, page.node));
        page.loadRecent();
        return page;
    }

    class StartPage {
        constructor(ws) {
            this.ws = ws;
            this.kind = "file";
            this.found = null;      // the merged inspection, or null
            this.seq = 0;           // the latest inspection wins
            this.busy = false;
            this.build();
        }

        build() {
            const ws = this.ws;
            this.input = h("input.sm-start-input", { type: "text", autocomplete: "off", spellcheck: "false",
                "aria-label": "Path of a cell table or a folder",
                placeholder: "Paste the path of a cell table or a folder…",
                oninput: () => this.typed(),
                onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); this.inspect([this.input.value.trim()]); } } });
            // Every mark is there from the start; `data-check` on the field shows one.
            this.check = h("span.sm-start-check", { "aria-hidden": "true" },
                h("span.sm-spin.sm-start-check-checking"), h("span.sm-start-check-ok", null, icon("check", "sm")),
                h("span.sm-start-check-bad", null, icon("warning", "sm")), h("span.sm-start-check-other", null, icon("image", "sm")));
            this.field = h("div.sm-start-field", { "data-check": "idle" },
                h("span.sm-start-field-icon", null, icon("fileTable", "sm")), this.input, this.check);
            const kind = window.ScimapUi.segmented({ label: "Browse for a file or a folder", value: this.kind,
                choices: [{ value: "file", label: "File", icon: "file" }, { value: "folder", label: "Folder", icon: "folder" }],
                onChange: (v) => { this.kind = v; } });
            this.browse = h("button.sm-btn.sm-btn-primary.sm-start-browse", { type: "button", onclick: () => this.pick() },
                icon("folder", "sm"), h("span", null, "Browse"));
            this.foundBox = h("div.sm-start-found", { hidden: true, role: "region", "aria-live": "polite", "aria-label": "Found" });
            this.card = h("section.sm-start-card", { "aria-label": "Add a cell table", "data-guide": "setup.drop" },
                h("div.sm-start-card-top", null,
                    h("span.sm-start-card-title", null, "New from a cell table"), kind.node),
                h("div.sm-start-row", null, this.field, this.browse),
                h("p.sm-start-formats", null, "CSV, TSV, Parquet, .h5ad or SpatialData (.zarr), or a folder of them" +
                    (desktop() ? " · or drop it here" : "")),
                this.foundBox);
            this.attachDrop();

            const alt = h("div.sm-start-alt", null,
                h("span.sm-start-alt-label", null, "Already in Plexora"),
                button("Open project", { icon: "image", onclick: (e) => ws.pickPlace(e.currentTarget, "project") }),
                button("Open dataset", { icon: "layers", onclick: (e) => ws.pickPlace(e.currentTarget, "dataset") }),
                button("Create dataset", { kind: "quiet", icon: "plus", onclick: () => ws.createDataset() }));

            this.recent = h("div.sm-start-recent-list", null, h("span.sm-start-quiet", null, "Loading…"));
            this.allLink = h("button.sm-start-link", { type: "button", hidden: true, onclick: (e) => this.allNotebooks(e.currentTarget) },
                h("span", null, "All notebooks"), icon("chevR", "xs"));
            const recent = h("section.sm-start-recent", { "aria-label": "Recent notebooks" },
                h("div.sm-start-recent-head", null, h("span.sm-start-section", null, "Recent"), this.allLink),
                this.recent);

            this.node = h("div.sm-start", null,
                h("header.sm-start-hero", null,
                    h("span.sm-start-mark", null, window.ScimapIcons.mark()),
                    h("h1", null, "Start a notebook"),
                    h("p", null, "Add a cell table, or open a project or dataset already in Plexora.")),
                this.card, alt, recent);
        }

        // -- choosing a path -------------------------------------------------

        typed() {
            clearTimeout(this.timer);
            const path = this.input.value.trim();
            if (!path) { this.show(null); return; }
            this.timer = setTimeout(() => this.inspect([path]), 450);
        }

        async pick() {
            const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
            if (!picker || typeof picker.pick !== "function") { this.ws.toast("The file browser is not available on this page."); return; }
            const folder = this.kind === "folder";
            const chosen = await picker.pick(folder
                ? { title: "Choose a folder of cell tables", accept: { directories: true }, select: "one" }
                : { title: "Choose cell tables", select: "many",
                    accept: { files: [".csv", ".tsv", ".txt", ".parquet", ".pq", ".h5ad"], datasets: ["zarr", "spatialdata"] } });
            const paths = (Array.isArray(chosen) ? chosen : chosen ? [chosen] : [])
                .map((c) => (typeof c === "string" ? c : c && c.path)).filter(Boolean);
            if (!paths.length) return;
            this.input.value = paths.length === 1 ? paths[0] : paths.length + " files in " + parentName(paths[0]);
            this.inspect(paths);
        }

        attachDrop() {
            if (!desktop()) return;
            // eslint-disable-next-line no-undef
            this.offDrop = attachDropTarget(this.card, {
                count: "many",
                accepts: () => true,
                hint: (paths) => ({ label: paths && paths.length > 1 ? "Read " + paths.length + " items" : "Read it", tone: "ok" }),
                onOver: (lit) => this.card.classList.toggle("is-over", Boolean(lit)),
                onDrop: (paths) => {
                    const list = Array.isArray(paths) ? paths : [paths];
                    this.input.value = list.length === 1 ? list[0] : list.length + " items from " + parentName(list[0]);
                    this.inspect(list);
                },
            });
        }

        /** Read each path and merge them: tables from every one, the rest counted. */
        async inspect(paths) {
            paths = paths.filter(Boolean);
            if (!paths.length) { this.show(null); return; }
            const seq = ++this.seq;
            this.field.dataset.check = "checking";
            this.paths = paths;
            let answers;
            try {
                answers = await Promise.all(paths.map((p) => API.inspectTable(p)));
            } catch (err) {
                if (seq !== this.seq) return;
                this.field.dataset.check = "bad";
                this.show({ error: err.message });
                return;
            }
            if (seq !== this.seq) return;
            const tables = [];
            const other = { count: 0, examples: [] };
            const warnings = [];
            let importable = false;
            let missing = 0;
            answers.forEach((a) => {
                (a.tables || []).forEach((t) => tables.push(t));
                if (a.other) { other.count += a.other.count || 0; other.examples.push(...(a.other.examples || [])); }
                if (a.kind === "other" && !(a.other && a.other.count)) { other.count += 1; other.examples.push(baseName(a.path)); }
                ((a.plan && a.plan.warnings) || []).forEach((w) => warnings.push(w));
                if (a.importable) importable = true;
                if (a.kind === "missing") missing += 1;
            });
            const single = answers.length === 1 ? answers[0] : null;
            const name = single ? single.name : parentName(paths[0]);
            this.field.dataset.check = missing ? "bad" : tables.some((t) => !t.error) ? "ok" : importable ? "other" : "bad";
            this.show({ tables, other, warnings, importable, missing, name, paths,
                folder: single ? single.kind === "folder" : true });
        }

        // -- what was found --------------------------------------------------

        show(found) {
            this.found = found;
            const box = this.foundBox;
            box.innerHTML = "";
            // A path longer than the box shows its end: the file or folder name.
            requestAnimationFrame(() => { if (document.activeElement !== this.input) this.input.scrollLeft = this.input.scrollWidth; });
            if (!found) { box.hidden = true; this.field.dataset.check = "idle"; return; }
            box.hidden = false;
            if (found.error) { box.append(this.note("warning", found.error)); return; }
            if (found.missing && !found.tables.length) {
                box.append(this.note("warning", "Nothing at this path."));
                return;
            }
            const usable = found.tables.filter((t) => !t.error);
            if (!usable.length) {
                if (found.importable) {
                    box.append(this.note("image", "This is an image or a vendor run, not a cell table. Plexora's import reads it into a project."),
                        h("div.sm-start-found-foot", null, h("span.sm-spacer"),
                            button("Import…", { kind: "primary", icon: "upload", onclick: () => this.importer() })));
                } else {
                    const said = found.tables.length ? found.tables[0].error
                        : found.folder ? "No cell tables in this folder." : "Not a cell table.";
                    box.append(this.note("warning", said));
                }
                return;
            }
            if (found.tables.length === 1) this.showOne(found.tables[0], found);
            else this.showMany(found);
        }

        note(glyph, text) {
            return h("div.sm-start-note" + (glyph === "warning" ? ".is-bad" : ""), null, icon(glyph, "sm"), h("span", null, text));
        }

        meta(t) {
            const bits = [FORMATS[t.format] || String(t.format || "").toUpperCase()];
            if (t.cells != null) bits.push(n(t.cells) + " cells");
            else if (t.size) bits.push(bytes(t.size));
            if (t.columns != null) bits.push(n(t.columns) + " columns");
            if (t.images && t.images.length > 1) bits.push(t.images.length + " images");
            return bits.join(" · ");
        }

        showOne(t, found) {
            const go = button("Create notebook", { kind: "primary", onclick: () => this.createOne(t, go) });
            this.append(
                h("div.sm-start-found-head", null, h("span.sm-start-section", null, "Found"),
                    h("span.sm-start-quiet", null, "becomes a project")),
                h("div.sm-start-table", null, icon("fileTable", "sm"),
                    h("span.sm-start-table-name", { title: t.path }, baseName(t.path)),
                    h("span.sm-start-table-meta", null, this.meta(t))),
                ...found.warnings.map((w) => this.note("info", w)),
                this.leftOut(found),
                h("div.sm-start-found-foot", null, h("span.sm-spacer"), go));
        }

        showMany(found) {
            const kit = window.ScimapKit;
            const picked = new Set(found.tables.filter((t) => !t.error).map((t) => t.path));
            const nameInput = h("input.sm-start-name", { type: "text", value: found.name || "", "aria-label": "Dataset name",
                spellcheck: "false", oninput: () => paintFoot() });
            const count = h("span.sm-start-quiet");
            const go = button("Create dataset notebook", { kind: "primary", onclick: () => this.createMany(found, picked, nameInput.value.trim(), go) });
            const paintFoot = () => {
                count.textContent = picked.size + " of " + found.tables.length + " tables · a project each";
                go.disabled = picked.size === 0 || !nameInput.value.trim();
            };
            const rows = found.tables.map((t) => {
                const box = kit.checkbox({ checked: picked.has(t.path), disabled: Boolean(t.error), label: baseName(t.path),
                    onChange: (on) => { if (on) picked.add(t.path); else picked.delete(t.path); paintFoot(); } });
                return h("label.sm-start-table" + (t.error ? ".is-off" : ""), { title: t.error || t.path }, box.node,
                    h("span.sm-start-table-name", null, baseName(t.path)),
                    h("span.sm-start-table-meta", null, t.error || this.meta(t)));
            });
            this.append(
                h("div.sm-start-found-head", null, h("span.sm-start-section", null, "Found"),
                    h("span.sm-start-quiet", null, found.tables.length + " cell tables")),
                h("label.sm-start-name-row", null, h("span", null, "Dataset"), nameInput),
                h("div.sm-start-tables", null, ...rows),
                ...found.warnings.map((w) => this.note("info", w)),
                this.leftOut(found),
                h("div.sm-start-found-foot", null, count, h("span.sm-spacer"), go));
            paintFoot();
        }

        /** DOM append prints a null as "null": only the parts there are. */
        append(...parts) {
            this.foundBox.append(...parts.filter(Boolean));
        }

        leftOut(found) {
            if (!found.other || !found.other.count) return null;
            const names = found.other.examples.slice(0, 3).join(", ");
            return h("p.sm-start-quiet.sm-start-left", null, n(found.other.count) + (found.other.count === 1 ? " other item" : " other items") +
                " left out" + (names ? " (" + names + (found.other.count > 3 ? ", …" : "") + ")" : "") + ".");
        }

        // -- making it -------------------------------------------------------

        working(btn, on, label) {
            this.busy = on;
            this.card.classList.toggle("is-busy", on);
            btn.disabled = on;
            if (on) { btn.dataset.label = btn.textContent; btn.innerHTML = ""; btn.append(h("span.sm-spin"), h("span", null, label)); }
            else if (btn.dataset.label) { btn.textContent = btn.dataset.label; }
        }

        async createOne(t, btn, splitBy) {
            if (this.busy) return;
            this.working(btn, true, "Creating…");
            try {
                const answer = await API.newTable(t.path, splitBy);
                this.ws.goNotebook(answer.notebook_id);
            } catch (err) {
                this.working(btn, false);
                if (err.code === "table_spans_images") {
                    // An AnnData holding several images: one project each, by the column that names them.
                    const images = (err.detail && err.detail.images) || {};
                    this.ws.menu(btn, Object.keys(images).map((column) => ({
                        label: "One project per image (" + images[column].length + ", by " + column + ")", icon: "layers",
                        onSelect: () => this.createOne(t, btn, column),
                    })).concat([{ sep: true }, { label: err.message, disabled: true }]));
                    return;
                }
                this.ws.toast(err.message);
            }
        }

        async createMany(found, picked, name, btn) {
            if (this.busy || !picked.size) return;
            this.working(btn, true, "Creating " + picked.size + " projects…");
            try {
                const answer = await API.newTables([...picked], name);
                if (answer.skipped && answer.skipped.length) {
                    this.ws.toast(answer.skipped.length + " left out: " + answer.skipped.map((s) => s.name).join(", "));
                }
                this.ws.goNotebook(answer.notebook_id);
            } catch (err) {
                this.working(btn, false);
                this.ws.toast(err.message);
            }
        }

        /** An image or a run: Plexora's own Import dialog makes the project(s), then a notebook opens on them. */
        importer() {
            const importer = window.PlexoraImportSample;
            if (!importer || typeof importer.open !== "function") { this.ws.toast("Plexora's import is not available on this page."); return; }
            importer.open({
                paths: this.found.paths,
                stay: true,
                onDone: async (done) => {
                    const names = ((done && (done.projects || [done.project])) || []).filter(Boolean);
                    if (!names.length) return;
                    if (names.length === 1) { this.ws.openContext("project", names[0]); return; }
                    try {
                        const places = await API.places();
                        const held = places.datasets.find((d) => names.every((p) => (d.projects || []).includes(p)));
                        if (held) { this.ws.openContext("dataset", held.id); return; }
                        this.ws.toast("Imported " + names.length + " projects: open one, or make a dataset of them.");
                        this.ws.openContext("project", names[0]);
                    } catch (err) { this.ws.toast(err.message); }
                },
            });
        }

        // -- recent ----------------------------------------------------------

        async loadRecent() {
            try {
                const places = await API.places();
                this.ws.places = places;
                this.contexts = this.group(places.notebooks || []);
                this.recent.innerHTML = "";
                if (!this.contexts.length) { this.recent.append(h("span.sm-start-quiet", null, "No notebooks yet.")); return; }
                this.recent.append(...this.contexts.slice(0, RECENT).map((c) => this.row(c)));
                this.allLink.hidden = this.contexts.length <= RECENT;
                if (!this.allLink.hidden) this.allLink.firstChild.textContent = "All notebooks (" + this.contexts.length + ")";
            } catch (err) {
                this.recent.textContent = err.message;
            }
        }

        /** One entry per project or dataset, newest first (the list comes newest first). */
        group(notebooks) {
            const out = new Map();
            notebooks.forEach((nb) => {
                const key = nb.context.kind + ":" + nb.context.id;
                const held = out.get(key);
                if (held) held.count += 1;
                else out.set(key, { nb, count: 1 });
            });
            return [...out.values()];
        }

        row(c) {
            const kind = c.nb.context.kind === "dataset" ? "Dataset" : "Project";
            return h("button.sm-start-recent-row", { type: "button", onclick: () => this.ws.goNotebook(c.nb.id) },
                h("span.sm-start-recent-icon", null, icon(c.nb.context.kind === "dataset" ? "layers" : "image", "sm")),
                h("span.sm-start-recent-text", null,
                    h("strong", null, c.nb.context.name),
                    h("span", null, kind + " · " + c.count + (c.count === 1 ? " notebook" : " notebooks"))),
                icon("chevR", "xs"));
        }

        allNotebooks(anchor) {
            this.ws.menu(anchor, this.contexts.map((c) => ({
                label: c.nb.context.name, icon: c.nb.context.kind === "dataset" ? "layers" : "image",
                hint: c.count + (c.count === 1 ? " notebook" : " notebooks"),
                onSelect: () => this.ws.goNotebook(c.nb.id),
            })), { scroll: true });
        }
    }

    return { render };
})();
