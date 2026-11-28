// Prepare data as a guided setup: a full page that walks through the data,
// its columns, the samples, how the values are read, and a review, before
// the working AnnData is made.
//
// Until the data is prepared the notebook is this page; afterwards the
// Prepare step's cog opens it again on Review. It opens on the first step
// that needs an answer, and on Review when none does, so a project whose
// columns were settled before is one press away from prepared.
//
// Nothing here is a copy: tables become Plexora projects, column answers are
// saved to the project (`api.update_project`, which tells open viewers), the
// samples sheet to the project or dataset. The workspace polls Plexora's
// records stamp and calls `refresh()` when something changed elsewhere.
window.ScimapSetup = (function () {
    "use strict";
    const { h, icon, button, n, tildePath } = window.ScimapDom;
    const API = window.ScimapApi;
    const STEPS = [
        { id: "data", label: "Data" },
        { id: "columns", label: "Columns" },
        { id: "samples", label: "Samples" },
        { id: "preprocess", label: "Preprocess" },
        { id: "review", label: "Review" },
    ];
    const TABLE_NAME = /\.(csv|tsv|txt|parquet|pq|h5ad)$/i;
    const UPLOADABLE = /\.(csv|tsv|txt|parquet|pq)$/i;
    const UPLOAD_LIMIT = 512 * 1024 * 1024;
    const ROLE_WORDS = { cell_id: "Cell ID", x: "X", y: "Y", image_id: "Image", celltype: "Cell type" };
    const STORE_KEY = "plexora.scimap.setup.";
    const NUCLEAR = /(dna|dapi|hoechst)/i;

    /** Text every marker name shares at its start or end, such as
     *  "_cellRingMask" or "Cell: ", when removing it leaves every name
     *  non-empty and distinct; "" when there is none. */
    function sharedAffix(names) {
        if (names.length < 2) return "";
        const ok = (cut) => {
            const out = names.map(cut);
            return out.every((x) => x.trim()) && new Set(out).size === names.length;
        };
        let suffix = names[0];
        names.forEach((n) => { while (suffix && !n.endsWith(suffix)) suffix = suffix.slice(1); });
        const sep = /^[\s_:.\-|/]/;
        while (suffix && !sep.test(suffix)) suffix = suffix.slice(1);
        if (suffix.length >= 2 && ok((n) => n.slice(0, n.length - suffix.length))) return suffix;
        let prefix = names[0];
        names.forEach((n) => { while (prefix && !n.startsWith(prefix)) prefix = prefix.slice(0, -1); });
        while (prefix && !/[\s_:.\-|/]$/.test(prefix)) prefix = prefix.slice(0, -1);
        if (prefix.length >= 2 && ok((n) => n.slice(prefix.length))) return prefix;
        return "";
    }

    function stripped(name, text) {
        return text ? name.split(text).join("") : name;
    }
    const TABULAR = ["csv", "parquet"];
    // Read as they are by Scimap Pro's io.init: an AnnData, or a SpatialData store's table.
    const ANNDATA = ["anndata", "spatialdata", "xenium"];

    function remember(nbId, step) {
        try {
            if (step) window.sessionStorage.setItem(STORE_KEY + nbId, step);
            else window.sessionStorage.removeItem(STORE_KEY + nbId);
        } catch (err) { /* a convenience, not state */ }
    }

    function remembered(nbId) {
        try { return window.sessionStorage.getItem(STORE_KEY + nbId); } catch (err) { return null; }
    }

    function reduced() {
        return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    }

    function plural(count, one, many) {
        return n(count) + " " + (count === 1 ? one : (many || one + "s"));
    }

    function listWords(items) {
        if (items.length <= 1) return items.join("");
        return items.slice(0, -1).join(", ") + " and " + items[items.length - 1];
    }

    class Setup {
        constructor(ws) {
            this.ws = ws;
            this.state = { step: null, seen: new Set(), drafts: {}, group: 0, sample: false, notice: null };
            this.data = null;
            this.plan = null;
            this.board = null;
            this.saving = false;
        }

        get nb() { return this.ws.view.notebook; }
        get prepare() { return this.nb.cells.find((c) => c.tool === "prepare"); }
        ctx() { return this.ws.ctx(); }

        // -- mounting ------------------------------------------------------------

        mount(main, step) {
            this.main = main;
            this.col = h("div.sm-setup-col");
            this.top = h("div.sm-setup-top");
            this.rail = h("nav.sm-setup-rail", { "aria-label": "Setup steps" });
            this.stage = h("div.sm-setup-stage");
            this.foot = h("footer.sm-setup-foot");
            this.col.append(this.top, this.rail, this.stage, this.foot);
            main.append(this.col);
            this.wanted = step || null;
            if (this.data) this.start();
            else this.stage.append(h("div.sm-setup-loading", null, h("span.sm-spin"), "Reading the data…"));
            return this.load().then(() => this.start());
        }

        unmount() {
            if (this.board) this.board.destroy();
            this.board = null;
            if (this.dropOff) this.dropOff();
            this.dropOff = null;
            this.main = null;
        }

        start() {
            if (!this.main || !this.data) return;
            const cell = this.prepare;
            this.running = Boolean(cell && (cell.state === "running" || cell.state === "queued"));
            if (!this.state.step) {
                const asked = this.wanted || remembered(this.nb.id);
                this.state.step = this.visible().some((s) => s.id === asked) ? asked : this.firstStep();
                this.state.seen.add(this.state.step);
            }
            remember(this.nb.id, this.state.step);
            this.paint();
        }

        async load() {
            const answer = await API.data(this.nb.id);
            this.data = answer.data;
            this.plan = null;
            return this.data;
        }

        // A record changed somewhere else in Plexora.
        async refresh() {
            const dirty = Object.values(this.state.drafts).some((d) => d && d.dirty);
            try {
                const answer = await API.data(this.nb.id);
                if (dirty && this.state.step === "columns") {
                    this.pendingData = answer.data;
                    this.state.notice = "This data changed in Plexora.";
                    this.paintFoot();
                    return;
                }
                this.data = answer.data;
                this.plan = null;
                this.state.drafts = {};
                this.paint();
            } catch (err) { /* the next tick tries again */ }
        }

        // The notebook view changed (a run started, ended, a setting saved).
        update() {
            if (!this.main) return;
            const cell = this.prepare;
            if (cell && cell.state === "done" && this.running && (cell.run || {}).run_id !== this.runFrom) {
                this.running = false;
                this.ws.closeSetup({ done: true });
                return;
            }
            const busy = cell && (cell.state === "running" || cell.state === "queued");
            if (busy || this.running !== Boolean(busy)) {
                this.running = Boolean(busy);
                this.paint();
            } else {
                this.paintTop();
            }
        }

        // -- steps -----------------------------------------------------------------

        tabular() {
            return (this.data.rows || []).filter((r) => r.has_table && r.supported && TABULAR.includes(r.type));
        }

        anndata() {
            return (this.data.rows || []).filter((r) => r.has_table && r.supported && ANNDATA.includes(r.type));
        }

        counts() {
            const t = this.ws.view.data_type || {};
            return Boolean(t.raw_counts) || /^st-/.test(String(t.mode || "")) ||
                (this.data.rows || []).some((r) => r.type === "xenium");
        }

        visible() {
            const d = this.data;
            const images = (d.images || []).length;
            const sheet = d.samples && (d.samples.columns || []).length;
            return STEPS.filter((s) => s.id !== "samples" || images > 1 || sheet || this.state.step === "samples");
        }

        groups() {
            const out = [];
            const byKey = new Map();
            this.tabular().forEach((r) => {
                const key = r.header_key || r.project;
                if (!byKey.has(key)) {
                    const group = { key, rows: [] };
                    byKey.set(key, group);
                    out.push(group);
                }
                byKey.get(key).rows.push(r);
            });
            // One AnnData split into a project per image is checked once.
            this.anndata().forEach((r) => {
                const key = "ad:" + r.src + "|" + (r.type || "");
                if (!byKey.has(key)) {
                    const group = { key, rows: [], anndata: true };
                    byKey.set(key, group);
                    out.push(group);
                }
                byKey.get(key).rows.push(r);
            });
            return out;
        }

        /** The projects of a group whose answers differ from the first one's. */
        differing(group) {
            const answer = (r) => JSON.stringify([["cell_id", "x", "y", "image_id", "celltype"].map((k) => (r.roles || {})[k] || null),
                Boolean(r.single_image), (r.marker_names || []).slice().sort()]);
            const first = answer(group.rows[0]);
            return group.rows.filter((r) => answer(r) !== first).map((r) => r.project);
        }

        draftOf(group) {
            const first = group.rows[0];
            const saved = this.state.drafts[group.key];
            if (saved) return saved;
            return { markers: (first.marker_names || []).slice(), metadata: (first.metadata || []).slice(),
                roles: Object.assign({}, first.roles || {}), single_image: Boolean(first.single_image),
                pixel_size: first.pixel_size, table_src: null, dirty: false,
                missing: first.missing || [] };
        }

        problems() {
            const d = this.data;
            const out = [];
            const rows = d.rows || [];
            if (!rows.length) out.push({ step: "data", text: "Add a cell table to analyze." });
            rows.forEach((r) => {
                if (!r.has_table) out.push({ step: "data", text: r.project + " has no cell table." });
                else if (!r.supported) out.push({ step: "data", text: r.project + ": " + r.status + "." });
            });
            this.groups().forEach((g) => {
                const draft = this.state.drafts[g.key];
                const missing = draft ? draft.missing || [] : g.rows[0].missing || [];
                if (missing.length) {
                    out.push({ step: "columns", group: g.key, text: (g.rows.length > 1 ? g.rows.length + " tables" : g.rows[0].project) +
                        ": choose the " + listWords(missing.map((m) => ROLE_WORDS[m] || m)) + " column." });
                }
            });
            const lic = (this.ws.status && this.ws.status.licence) || {};
            const zarr = rows.filter((r) => r.has_table && (r.type === "spatialdata" || /\.zarr\/?$/i.test(String(r.src || ""))));
            if (zarr.length && !lic.licensed) {
                out.push({ step: "review", licence: true, text: (zarr.length === 1 ? zarr[0].project + " is" : zarr.length + " projects are") +
                    " a .zarr store, which Scimap Pro reads with a license; Starter reads .h5ad, CSV and Parquet." });
            }
            const runs = rows.filter((r) => r.type === "xenium");
            if (runs.length && d.cap && d.cells > d.cap) {
                out.push({ step: "review", licence: true, text: "A Xenium run of " + n(d.cells) + " cells needs a license; Starter reads up to " + n(d.cap) + " cells." });
            }
            const chosen = ((this.prepare && this.prepare.params) || {}).log;
            (d.problems || []).forEach((text) => {
                if (/columns first|no cell table/i.test(text)) return;
                // Settled on this page since the data was read: a log1p choice for all.
                if (/logged values/i.test(text) && chosen !== undefined && chosen !== null) return;
                out.push({ step: /log/i.test(text) ? "preprocess" : "review", text: text.replace(/\.?$/, ".") });
            });
            if (this.plan) {
                (this.plan.problems || []).forEach((text) => {
                    if (out.some((p) => p.text === text) || /no column marked|no cell table|log-transformed|logged values/i.test(text)) return;
                    out.push({ step: "review", text });
                });
            }
            return out;
        }

        problemsIn(step) {
            return this.problems().filter((p) => p.step === step);
        }

        needs(step) {
            if (this.problemsIn(step).length) return true;
            if (step === "columns") {
                return this.groups().some((g) => !g.anndata && (g.rows[0].suggested || []).length);
            }
            return false;
        }

        firstStep() {
            const order = this.visible().map((s) => s.id);
            return order.find((id) => id !== "review" && this.needs(id)) || "review";
        }

        index(step) {
            return this.visible().findIndex((s) => s.id === step);
        }

        // -- moving ----------------------------------------------------------------

        async go(step, opts) {
            const o = opts || {};
            if (this.saving || !step || step === this.state.step) return;
            const from = this.state.step;
            if (from === "columns") {
                const ok = await this.saveColumns(Boolean(o.confirm));
                if (!ok) return;
            }
            if (from !== "columns") this.savedNote = null;
            const dir = this.index(step) >= this.index(from) ? "next" : "back";
            this.state.step = step;
            this.state.seen.add(step);
            if (step === "columns" && typeof o.group === "number") this.state.group = o.group;
            remember(this.nb.id, step);
            this.paint(dir);
        }

        async next() {
            const order = this.visible().map((s) => s.id);
            const step = this.state.step;
            if (step === "review") return this.run();
            if (this.blocked()) return;
            if (step === "columns") {
                const groups = this.groups();
                if (this.state.group < groups.length - 1) {
                    const ok = await this.saveColumns(true);
                    if (!ok) return;
                    this.state.group += 1;
                    this.paint("next");
                    return;
                }
            }
            const at = order.indexOf(step);
            await this.go(order[Math.min(order.length - 1, at + 1)], { confirm: true });
        }

        async back() {
            const order = this.visible().map((s) => s.id);
            const step = this.state.step;
            if (step === "columns" && this.state.group > 0) {
                const ok = await this.saveColumns(false);
                if (!ok) return;
                this.state.group -= 1;
                this.paint("back");
                return;
            }
            const at = order.indexOf(step);
            if (at > 0) await this.go(order[at - 1]);
        }

        blocked() {
            const step = this.state.step;
            if (step === "data") {
                if (!(this.data.rows || []).length) return "Add a cell table to continue";
                return "";
            }
            if (step === "columns") {
                const group = this.groups()[this.state.group];
                if (!group) return "";
                const draft = this.draftOf(group);
                const missing = draft.missing || [];
                if (missing.length) return "Choose the " + listWords(missing.map((m) => ROLE_WORDS[m] || m)) + " column";
            }
            return "";
        }

        /** Save the Columns step's drafts to the projects. `confirm` saves a
         *  group nobody edited too, so its suggestions become answers. */
        async saveColumns(confirm) {
            const groups = this.groups();
            const current = groups[this.state.group];
            const todo = groups.filter((g) => {
                const draft = this.state.drafts[g.key];
                if (draft && draft.dirty) return true;
                return confirm && g === current && !(this.draftOf(g).missing || []).length &&
                    (this.differing(g).length || (!g.anndata && (g.rows[0].suggested || []).length));
            });
            if (!todo.length) return true;
            this.saving = true;
            this.paintFoot("Saving…");
            try {
                let answer = null;
                for (const g of todo) {
                    const draft = this.draftOf(g);
                    if ((draft.missing || []).length) continue;
                    const edits = { roles: draft.roles, projects: g.rows.map((r) => r.project) };
                    if (!g.anndata) {
                        edits.markers = draft.markers;
                        edits.metadata = draft.metadata;
                        edits.single_image = draft.single_image;
                    }
                    if (draft.pixel_size !== g.rows[0].pixel_size && draft.pixel_size !== undefined) edits.pixel_size = draft.pixel_size ?? "";
                    if (draft.table_src) edits.table_src = draft.table_src;
                    answer = await API.editProject(this.nb.id, g.rows[0].project, edits);
                    delete this.state.drafts[g.key];
                    this.savedNote = "Saved to " + (g.rows.length > 1 ? g.rows.length + " projects" : g.rows[0].project);
                }
                if (answer) {
                    this.data = answer.data;
                    this.plan = null;
                    this.ws.apply(answer.view);
                }
                return true;
            } catch (err) {
                this.ws.toast(err.message);
                return false;
            } finally {
                this.saving = false;
                this.paintFoot();
            }
        }

        close() {
            if (this.state.step === "columns" && Object.values(this.state.drafts).some((d) => d && d.dirty)) {
                this.saveColumns(false).then((ok) => { if (ok) this.ws.closeSetup(); });
                return;
            }
            this.ws.closeSetup();
        }

        run() {
            if (this.problems().length) return;
            const cell = this.prepare;
            if (!cell) return;
            const body = {};
            if (this.state.sample && this.data.cap) body.sample = this.data.cap;
            this.runFrom = cell.run && cell.run.run_id;
            this.running = true;
            this.paint();
            this.ws.run(cell.id, body);
        }

        key(e) {
            if (!this.main) return false;
            if (document.querySelector(".sm-menu, .sm-vpick, .sm-ui-pop, .sm-dialog, dialog[open]")) return false;
            const tag = (e.target && e.target.tagName) || "";
            const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || Boolean(e.target && e.target.isContentEditable);
            if (e.key === "Escape" && !typing) { e.preventDefault(); this.close(); return true; }
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && this.state.step === "review" && !this.running) {
                e.preventDefault();
                this.run();
                return true;
            }
            if (e.key === "Enter" && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && !typing &&
                !/^(BUTTON|A)$/.test(tag) && !this.running && this.state.step !== "review") {
                e.preventDefault();
                this.next();
                return true;
            }
            return false;
        }

        // -- painting --------------------------------------------------------------

        paint(dir) {
            if (!this.main || !this.data) return;
            this.paintTop();
            this.paintRail();
            this.paintStage(dir);
            this.paintFoot();
        }

        paintTop() {
            if (!this.top) return;
            const context = this.nb.context;
            const w = this.ws.view.working || {};
            this.top.innerHTML = "";
            this.top.append(
                h("div.sm-setup-heading", null,
                    h("h1", null, "Prepare data"),
                    h("p", null, w.exists ? "Change how the data is read, then prepare it again. The steps you ran stay until you rerun them."
                        : "A few steps to turn " + (context.kind === "dataset" ? "these tables" : "your table") + " into the file Scimap Pro analyzes.")),
                h("button.sm-icon-btn.sm-setup-x", { type: "button", "aria-label": "Close setup (Esc)", title: "Close  Esc",
                    onclick: () => this.close() }, icon("x")));
        }

        paintRail() {
            const steps = this.visible();
            const at = this.index(this.state.step);
            const list = h("ol.sm-setup-steps");
            steps.forEach((s, i) => {
                const problem = this.problemsIn(s.id).length > 0 && (i < at || this.state.seen.has(s.id));
                const done = !problem && s.id !== this.state.step && s.id !== "review" &&
                    (i < at || this.state.seen.has(s.id)) && !this.needsLook(s.id);
                const current = s.id === this.state.step;
                const cls = (current ? ".is-current" : "") + (done ? ".is-done" : "") + (problem ? ".is-warn" : "");
                list.append(h("li.sm-setup-steps-item" + cls, null,
                    h("button", { type: "button", "data-guide": "setup.step:" + s.id, "aria-current": current ? "step" : null,
                        disabled: this.running || null, onclick: () => this.go(s.id) },
                    h("span.sm-setup-dot", { "aria-hidden": "true" }, problem ? icon("warning", "xs") : done ? icon("check", "xs") : String(i + 1)),
                    h("span.sm-setup-steps-label", null, s.label))));
            });
            list.style.setProperty("--done", String(Math.max(0, at) / Math.max(1, steps.length - 1)));
            list.style.setProperty("--n", String(steps.length));
            this.rail.innerHTML = "";
            this.rail.append(list);
        }

        needsLook(step) {
            return step === "columns" && this.groups().some((g) => !g.anndata && (g.rows[0].suggested || []).length) &&
                this.state.step !== "review" && !this.state.seen.has("columns");
        }

        paintStage(dir) {
            if (this.board) { this.board.destroy(); this.board = null; }
            if (this.dropOff) { this.dropOff(); this.dropOff = null; }
            const node = h("section.sm-setup-step", { "data-guide": "setup.step:" + this.state.step, "aria-live": "off" });
            const step = this.running ? "running" : this.state.step;
            this.col.classList.toggle("is-wide", step === "columns" && this.groups().some((g) => !g.anndata));
            try {
                ({ data: () => this.stepData(node), columns: () => this.stepColumns(node), samples: () => this.stepSamples(node),
                    preprocess: () => this.stepPreprocess(node), review: () => this.stepReview(node),
                    running: () => this.stepRunning(node) })[step]();
            } catch (err) {
                console.error(err); // eslint-disable-line no-console
                node.append(h("div.sm-failure", null, h("p", null, "This step could not be drawn: " + err.message)));
            }
            const old = this.stage.firstChild;
            const from = this.stage.isConnected ? this.stage.getBoundingClientRect().height : null;
            if (dir && old && !reduced()) {
                node.classList.add("is-enter", dir === "back" ? "is-from-left" : "is-from-right");
                this.stage.innerHTML = "";
                this.stage.append(node);
                window.ScimapDom.slide(this.stage, from, 200);
                requestAnimationFrame(() => requestAnimationFrame(() => node.classList.remove("is-enter")));
                const main = this.main;
                if (main && main.scrollTop > 0) main.scrollTo({ top: 0, behavior: "smooth" });
            } else {
                this.stage.innerHTML = "";
                this.stage.append(node);
            }
        }

        paintFoot(busyText) {
            if (!this.foot || !this.data) return;
            this.foot.innerHTML = "";
            if (this.running) {
                this.foot.classList.add("is-hidden");
                return;
            }
            this.foot.classList.remove("is-hidden");
            const step = this.state.step;
            const order = this.visible().map((s) => s.id);
            const first = order.indexOf(step) === 0 && !(step === "columns" && this.state.group > 0);
            const why = busyText ? "" : this.blocked();
            const note = h("span.sm-setup-note" + (why ? ".is-warn" : ""), { role: "status", "aria-live": "polite" });
            if (busyText) note.append(h("span.sm-spin"), busyText);
            else if (this.state.notice) {
                note.classList.add("is-warn");
                note.append(icon("info", "xs"), this.state.notice + " ",
                    h("button.sm-btn-link", { type: "button", onclick: () => {
                        this.state.notice = null;
                        this.state.drafts = {};
                        if (this.pendingData) this.data = this.pendingData;
                        this.pendingData = null;
                        this.paint();
                    } }, "Reload"));
            } else if (why) note.append(icon("warning", "xs"), why);
            else if (this.savedNote) {
                note.classList.add("is-ok");
                note.append(icon("check", "xs"), this.savedNote);
                const said = this.savedNote;
                setTimeout(() => { if (this.savedNote === said) { this.savedNote = null; note.classList.add("is-fading"); } }, 2600);
            } else if (step === "review") {
                note.append("Runs on this computer · your tables are not changed");
            }
            let primary;
            if (step === "review") {
                const problems = this.problems();
                primary = button("Prepare data", { kind: "primary", icon: "play", disabled: problems.length || this.saving || null,
                    title: problems.length ? problems[0].text : "Prepare data  ⌘↵", onclick: () => this.run() });
                primary.setAttribute("data-guide", "setup.run");
            } else {
                const groups = this.groups();
                const label = step === "columns" && this.state.group < groups.length - 1 ? "Next table" : "Next";
                primary = h("button.sm-btn.sm-btn-primary", { type: "button", disabled: Boolean(why) || this.saving || null,
                    "data-guide": "setup.next", onclick: () => this.next() }, h("span", null, label), icon("chevR", "xs"));
            }
            this.foot.append(
                first ? h("span") : h("button.sm-btn.sm-btn-quiet", { type: "button", disabled: this.saving || null, onclick: () => this.back() },
                    icon("chevL", "xs"), h("span", null, "Back")),
                h("span.sm-spacer"), note, primary);
        }

        head(node, title, lede) {
            node.append(h("div.sm-setup-step-head", null, h("h2", null, title), lede ? h("p", null, lede) : null));
        }

        // -- 1. Data ------------------------------------------------------------------

        stepData(node) {
            const d = this.data;
            const rows = d.rows || [];
            this.head(node, "What do you want to analyze?",
                rows.length ? "Each table is a project in Plexora. Add more to analyze them together."
                    : "Add a cell table: one row per cell, with its position and a column per marker.");
            if (rows.length) {
                const list = h("div.sm-setup-tables");
                rows.forEach((r) => list.append(this.tableCard(r)));
                node.append(list);
            }
            if (this.state.split) node.append(this.splitCard());
            node.append(this.dropZone(rows.length > 0));
            node.append(h("div.sm-setup-links", null,
                h("button.sm-btn-link", { type: "button", onclick: (e) => this.addExisting(e.currentTarget) }, icon("plus", "xs"), "Add existing projects"),
                h("span.sm-setup-sep", { "aria-hidden": "true" }, "·"),
                h("button.sm-btn-link", { type: "button", onclick: () => this.importMore() }, icon("upload", "xs"), "More ways to import…")));
            if (rows.length > 1 && d.context.kind === "dataset") node.append(this.datasetLine());
        }

        tableCard(r) {
            const facts = [];
            if (r.has_table) {
                facts.push(r.kind);
                if (r.cells !== null && r.cells !== undefined) facts.push(plural(r.cells, "cell"));
                if (r.markers) facts.push(plural(r.markers, ANNDATA.includes(r.type) ? "variable" : "marker"));
            }
            let status;
            if (!r.has_table) status = h("span.sm-setup-status.is-warn", null, icon("warning", "xs"), "No cell table");
            else if (!r.supported) status = h("span.sm-setup-status.is-warn", null, icon("warning", "xs"), r.status);
            else if ((r.missing || []).length) status = h("span.sm-setup-status.is-warn", null, icon("warning", "xs"), "Columns needed");
            else if ((r.suggested || []).length && TABULAR.includes(r.type)) status = h("span.sm-setup-status.is-todo", null, "Check columns");
            else status = h("span.sm-setup-status.is-ok", null, icon("check", "xs"), "Ready");
            const dataset = this.data.context.kind === "dataset" && this.data.rows.length > 1;
            const more = h("button.sm-icon-btn.sm-icon-btn-sm", { type: "button", "aria-label": "More for " + r.project,
                onclick: (e) => this.ws.menu(e.currentTarget, [
                    { label: "Open in the viewer", icon: "tv", onSelect: () => { window.location.href = this.ws.viewerHref(r.project); } },
                    r.has_table ? null : { label: "Import a table into " + r.project + "…", icon: "upload", onSelect: () => this.importInto(r.project) },
                    { sep: true },
                    { label: "Remove from the dataset", icon: "x", disabled: !dataset, onSelect: () => this.remove(r.project) },
                ].filter(Boolean)) }, icon("dots"));
            return h("div.sm-setup-table", null,
                h("span.sm-setup-table-icon", null, icon(r.type === "xenium" ? "grid" : ANNDATA.includes(r.type) ? "database" : "table")),
                h("div.sm-setup-table-text", null,
                    h("strong", null, r.project),
                    h("span", null, facts.join(" · ") || (r.file || ""))),
                status, more);
        }

        dropZone(compact) {
            const area = dropArea(this.ws, (paths, busy) => this.addPaths(paths, busy), () => this.browse(), compact);
            this.dropOff = area.off;
            return area.node;
        }

        // A table of several images: a Plexora project is one image, so it
        // becomes one project per image, analyzed together.
        splitCard() {
            const split = this.state.split;
            const columns = Object.keys(split.images || {});
            let column = split.column || columns[0];
            const values = () => (split.images[column] || []);
            const text = h("span");
            const paintText = () => {
                const v = values();
                text.textContent = v.length + " images in the column " + column + ": " + v.slice(0, 5).join(", ") + (v.length > 5 ? " …" : "") + ".";
                go.querySelector("span").textContent = "Make " + v.length + " projects";
            };
            const go = button("Make projects", { kind: "primary", class: "sm-btn-sm", onclick: () => this.addPaths([split.path], null, column) });
            const pick = columns.length > 1 ? h("select", { "aria-label": "Column that names the image" },
                columns.map((c) => h("option", { value: c, selected: c === column || null }, c))) : null;
            if (pick) pick.addEventListener("change", () => { column = pick.value; paintText(); });
            paintText();
            return h("div.sm-setup-card.is-notice", null,
                h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("layers")),
                    h("div.sm-setup-row-text", null,
                        h("strong", null, split.name + " holds several images"),
                        text,
                        h("span", null, "A project is one image, so each becomes its own project, reading its own cells, analyzed together as a dataset."))),
                h("div.sm-setup-sub", null, pick ? h("label.sm-setup-field", null, h("span", null, "Image column"), pick) : null,
                    go, h("button.sm-btn-link.is-quiet", { type: "button", onclick: () => { this.state.split = null; this.paintStage(); } }, "Cancel")));
        }

        async browse() {
            const path = await pickTable();
            if (path) this.addPaths([path]);
        }

        async addPaths(paths, busy, splitBy) {
            const added = [];
            for (const path of paths) {
                const name = String(path).replace(/[\\/]+$/, "").split(/[\\/]/).pop();
                if (busy) busy(name);
                try {
                    const answer = await API.addTable(this.nb.id, path, splitBy);
                    this.data = answer.data;
                    this.plan = null;
                    this.state.split = null;
                    this.ws.apply(answer.view);
                    added.push(...(answer.added_all || [answer.added]));
                } catch (err) {
                    if (err.code === "table_spans_images") {
                        // Asked on the page: one project per image.
                        this.state.split = Object.assign({ name }, err.detail);
                        this.paintStage();
                    } else this.ws.toast(err.message);
                }
            }
            if (busy) busy(null);
            if (added.length) {
                this.ws.toast(added.length === 1 ? "Added " + added[0] + " to Plexora." : "Added " + added.length + " projects to Plexora.");
                this.paint();
            }
        }

        addExisting(anchor) {
            const data = this.data;
            window.ScimapPrepare.addProjectsPopover(anchor, this.ctx(), data, (fresh) => {
                this.data = fresh;
                this.plan = null;
                this.paint();
            });
        }

        importMore() {
            const importer = window.PlexoraImportSample;
            if (!importer || typeof importer.open !== "function") { this.ws.toast("Plexora's import is not available on this page."); return; }
            const context = this.data.context;
            importer.open({
                stay: true,
                dataset: context.kind === "dataset" ? { id: context.id, name: context.name } : undefined,
                onDone: async (done) => {
                    const names = ((done && (done.projects || [done.project])) || []).filter(Boolean)
                        .filter((name) => !context.projects.includes(name));
                    try {
                        const answer = names.length ? await API.editData(this.nb.id, { add: names }) : await API.data(this.nb.id);
                        if (answer.view) this.ws.apply(answer.view);
                        this.data = answer.data;
                        this.plan = null;
                        this.paint();
                    } catch (err) { this.ws.toast(err.message); }
                },
            });
        }

        importInto(project) {
            const importer = window.PlexoraImportSample;
            if (!importer || typeof importer.open !== "function") { this.ws.toast("Plexora's import is not available on this page."); return; }
            importer.open({ sample: project, stay: true, onDone: () => this.load().then(() => this.paint()) });
        }

        async remove(project) {
            try {
                const answer = await API.editData(this.nb.id, { remove: project });
                this.ws.apply(answer.view);
                this.data = answer.data;
                this.plan = null;
                this.paint();
                this.ws.toast(project + " left " + answer.data.context.name + ".", { label: "Undo", run: async () => {
                    const back = await API.editData(this.nb.id, { add: [project] });
                    this.ws.apply(back.view);
                    this.data = back.data;
                    this.paint();
                } });
            } catch (err) { this.ws.toast(err.message); }
        }

        datasetLine() {
            const context = this.data.context;
            const line = h("div.sm-setup-dataset", null, icon("layers", "sm"));
            const show = () => {
                line.innerHTML = "";
                line.append(icon("layers", "sm"), h("span", null, "Analyzed together as the dataset ", h("strong", null, context.name)),
                    h("button.sm-btn-link", { type: "button", onclick: edit }, "Rename"));
            };
            const edit = () => {
                const input = h("input.sm-input", { value: context.name, "aria-label": "Dataset name" });
                let finished = false;
                const done = async (save) => {
                    if (finished) return;
                    finished = true;
                    const name = input.value.trim();
                    if (!save || !name || name === context.name) { show(); return; }
                    try {
                        const answer = await API.editData(this.nb.id, { rename: name });
                        this.ws.apply(answer.view);
                        this.data = answer.data;
                        this.paint();
                    } catch (err) { this.ws.toast(err.message); show(); }
                };
                input.addEventListener("keydown", (e) => {
                    if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); done(true); }
                    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(false); }
                });
                input.addEventListener("blur", () => done(true));
                line.innerHTML = "";
                line.append(icon("layers", "sm"), h("span", null, "Dataset name"), input);
                setTimeout(() => { input.focus(); input.select(); }, 0);
            };
            show();
            return line;
        }

        // -- 2. Columns ---------------------------------------------------------------

        stepColumns(node) {
            const groups = this.groups();
            if (!groups.length) {
                this.head(node, "Columns", "Add a cell table first.");
                node.append(h("button.sm-btn", { type: "button", onclick: () => this.go("data") }, icon("chevL", "xs"), h("span", null, "Back to Data")));
                return;
            }
            if (this.state.group >= groups.length) this.state.group = 0;
            const group = groups[this.state.group];
            const first = group.rows[0];
            const names = group.rows.map((r) => r.project);
            if (group.anndata && first.type === "xenium") {
                this.head(node, "Read from the Xenium run " + first.file, "Scimap Pro's Xenium reader reads the run itself; there is nothing to sort.");
            } else if (group.anndata) {
                this.head(node, "Check how " + first.file + " is read", (first.type === "spatialdata" ? "A SpatialData table says" : "An AnnData file says")+" which columns are features and which are metadata. Only the roles it cannot say are asked here.");
            } else {
                this.head(node, "Sort the columns of " + (group.rows.length > 1 ? group.rows.length + " tables" : first.file),
                    "Two things to check. Suggestions come from the column names.");
            }
            if (groups.length > 1) {
                const tabs = h("div.sm-setup-groups", { role: "tablist", "aria-label": "Tables" });
                groups.forEach((g, i) => {
                    const missing = (this.draftOf(g).missing || []).length;
                    tabs.append(h("button.sm-setup-group" + (i === this.state.group ? ".is-on" : "") + (missing ? ".is-warn" : ""), {
                        type: "button", role: "tab", "aria-selected": String(i === this.state.group),
                        onclick: async () => {
                            if (i === this.state.group) return;
                            const ok = await this.saveColumns(false);
                            if (!ok) return;
                            this.state.group = i;
                            this.paint(i > this.state.group ? "next" : "back");
                        },
                    }, icon(g.anndata ? "database" : "table", "xs"),
                    h("span", null, g.rows[0].project + (g.rows.length > 1 ? " + " + (g.rows.length - 1) : ""))));
                });
                node.append(tabs);
            }
            if (group.rows.length > 1) {
                node.append(h("p.sm-setup-applies", null, icon("copy", "xs"),
                    "Applies to " + group.rows.length + " tables with the same columns: " + listWords(names) + "."));
                // Their answers differ today: say whose are shown, and that
                // continuing gives the others the same.
                const differ = this.differing(group);
                if (differ.length && !this.state.drafts[group.key]) {
                    node.append(h("p.sm-setup-applies.is-warn", null, icon("warning", "xs"),
                        listWords(differ) + (differ.length === 1 ? " has" : " have") + " different answers now. These are " +
                        first.project + "'s; continuing gives " + (differ.length === 1 ? "it" : "them") + " the same."));
                }
            }
            if (group.anndata) {
                node.append(this.anndataColumns(group));
                return;
            }
            const draft = this.draftOf(group);
            const host = h("div.sm-setup-board");
            node.append(host);
            this.board = window.ScimapColumns.mount(host, {
                columns: first.columns || [],
                markers: draft.markers, metadata: draft.metadata, roles: draft.roles,
                singleImage: draft.single_image,
                suggested: this.state.drafts[group.key] ? [] : first.suggested || [],
                name: first.project,
                onChange: (value) => {
                    this.state.drafts[group.key] = Object.assign({}, this.draftOf(group), value, { dirty: true });
                    this.paintFoot();
                    this.paintRail();
                },
            });
            node.append(this.moreLine(group));
        }

        moreLine(group) {
            const first = group.rows[0];
            const local = this.state;
            const open = Boolean(local.more);
            const body = h("div.sm-setup-more-body");
            if (open) {
                const draft = this.draftOf(group);
                const grid = h("div.sm-kv.is-wide");
                if (!first.image) {
                    const pixel = h("input.sm-input.sm-setup-num", { value: draft.pixel_size ?? "", inputmode: "decimal", placeholder: "—", "aria-label": "Pixel size, µm per pixel" });
                    pixel.addEventListener("change", () => {
                        const v = pixel.value.trim();
                        this.state.drafts[group.key] = Object.assign({}, this.draftOf(group), { pixel_size: v === "" ? null : v, dirty: true });
                        this.paintFoot();
                    });
                    grid.append(h("span.sm-kv-k", null, "Pixel size"),
                        h("span.sm-setup-inline", null, pixel, h("span.sm-muted", null, "µm per pixel · for distances and the scale bar")));
                }
                if (group.rows.length === 1) {
                    grid.append(h("span.sm-kv-k", null, "Table file"),
                        h("span.sm-setup-inline", null, h("span.sm-mono-text", null, tildePath(draft.table_src || first.src)),
                            button("Replace…", { class: "sm-btn-sm", onclick: async () => {
                                const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
                                if (!picker || typeof picker.pick !== "function") return;
                                const chosen = await picker.pick({ mode: "file", title: "Choose the new cell table", start: first.src });
                                const path = chosen && (typeof chosen === "string" ? chosen : chosen.path || chosen[0]);
                                if (!path) return;
                                this.state.drafts[group.key] = Object.assign({}, this.draftOf(group), { table_src: path, dirty: true });
                                const ok = await this.saveColumns(false);
                                if (ok) this.paint();
                            } })));
                }
                body.append(grid);
            }
            return h("div.sm-setup-more", null,
                h("button.sm-advanced", { type: "button", "aria-expanded": String(open), onclick: () => { local.more = !open; this.paintStage(); } },
                    icon("chevR"), "More"), open ? body : null);
        }

        anndataColumns(group) {
            const first = group.rows[0];
            if (first.type === "xenium") {
                return h("div.sm-setup-ad", null,
                    h("p.sm-setup-ad-facts", null, icon("check", "xs"),
                        h("span", null, plural(first.markers || 0, "feature") + " (genes and control probes) from the run's cell-feature matrix.")),
                    h("p.sm-setup-ad-facts", null, icon("check", "xs"),
                        h("span", null, "Cell positions in µm, cell and nucleus areas and transcript counts from its cells.parquet.")),
                    h("p.sm-setup-ad-facts", null, icon("check", "xs"),
                        h("span", null, "Each cell keeps its id in Plexora, so results are drawn on the right cells in the viewer.")));
            }
            const draft = this.draftOf(group);
            const obs = first.metadata || [];
            const wrap = h("div.sm-setup-ad");
            wrap.append(h("p.sm-setup-ad-facts", null, icon("check", "xs"),
                h("span", null, plural(first.markers || 0, "variable") + " are the features, " +
                    plural(obs.length, "obs column") + " " + (obs.length === 1 ? "is" : "are") + " metadata.")));
            const set = (key, value) => {
                const roles = Object.assign({}, draft.roles, { [key]: value || null });
                const missing = (first.missing || []).filter((m) => !roles[m]);
                this.state.drafts[group.key] = Object.assign({}, draft, { roles, missing, dirty: true });
                this.paintFoot();
            };
            const split = (first.subset || {}).column;
            if (split) {
                wrap.append(h("p.sm-setup-ad-facts", null, icon("check", "xs"),
                    h("span", null, "Each project is one image of this file: " +
                        listWords(group.rows.map((r) => (r.subset || {}).value).filter(Boolean)) + ", by " + split + ".")));
            }
            const pickers = split ? [["celltype", "Cell type", "None"]] : [["image_id", "Image column", "One image"], ["celltype", "Cell type", "None"]];
            (first.missing || []).forEach((m) => pickers.unshift([m, ROLE_WORDS[m] + " position", "Choose…"]));
            const grid = h("div.sm-setup-ad-grid");
            pickers.forEach(([key, label, empty]) => {
                const select = h("select", { "aria-label": label },
                    h("option", { value: "" }, empty),
                    obs.map((c) => h("option", { value: c, selected: c === draft.roles[key] || null }, c)));
                select.addEventListener("change", () => set(key, select.value));
                grid.append(h("label.sm-setup-ad-pick", null, h("span", null, label), select));
            });
            wrap.append(grid);
            if (window.ScimapPicker) window.ScimapPicker.upgrade(wrap, { theme: "light" });
            return wrap;
        }

        // -- 3. Samples ---------------------------------------------------------------

        stepSamples(node) {
            this.head(node, "Describe the samples",
                "Optional. Columns such as patient or treatment, one row per image. Needed later to compare groups.");
            const cell = this.prepare;
            const ctx = this.ctx();
            const local = ctx.local(cell.id);
            local.data = this.data;
            node.append(h("div.sm-setup-card", null, window.ScimapPrepare.samplesBlock(cell, ctx, this.data, (fresh) => {
                if (!fresh) return this.load().then(() => this.paintStage());
                this.data = fresh;
                this.paintStage();
                return Promise.resolve();
            })));
        }

        // -- 4. Preprocess ------------------------------------------------------------

        logChoice() {
            const params = (this.prepare && this.prepare.params) || {};
            if (params.log !== undefined && params.log !== null) return { on: Boolean(params.log), chosen: true };
            const rows = this.tabular();
            const defaults = rows.map((r) => r.log_default).filter((v) => v !== null && v !== undefined);
            return { on: defaults.length ? defaults.every(Boolean) : true, chosen: false, mixed: new Set(defaults).size > 1 };
        }

        stepPreprocess(node) {
            const counts = this.counts();
            const tab = this.tabular();
            this.head(node, "How the values are read", counts ? "Counts are kept as they are; the next steps normalize them."
                : tab.length ? "Choose the markers to keep and whether to log-transform the intensities." : "The file is read as it is.");
            const cell = this.prepare;
            const ctx = this.ctx();
            const common = (this.data.markers && this.data.markers.common) || [];
            if (tab.length && common.length && !counts) {
                const params = cell.params || {};
                const chosen = params.markers && params.markers.length ? params.markers.filter((m) => common.includes(m)) : common;
                const out = (this.data.markers && this.data.markers.left_out) || [];
                node.append(h("div.sm-setup-card", null,
                    h("div.sm-setup-row", null,
                        h("span.sm-setup-row-icon", null, icon("grid")),
                        h("div.sm-setup-row-text", null,
                            h("strong", null, "Markers"),
                            h("span", null, chosen.length === common.length ? "All " + plural(common.length, "marker") : chosen.length + " of " + plural(common.length, "marker"),
                                out.length ? " · " + plural(out.length, "marker") + " not in every table " + (out.length === 1 ? "is" : "are") + " left out" : "")),
                        button("Choose…", { class: "sm-btn-sm", onclick: (e) => ctx.chooseMarkers(e.currentTarget, common, chosen, (picked) => {
                            ctx.setParams(cell.id, { markers: picked.length === common.length ? null : picked }, true);
                            setTimeout(() => this.paintStage(), 0);
                        }) }))));
            }
            if (tab.length && common.length && !counts) node.append(this.namesCard(common));
            if (counts) {
                node.append(h("div.sm-setup-card", null, h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("info")),
                    h("div.sm-setup-row-text", null, h("strong", null, "Counts stay as they are"),
                        h("span", null, "Normalize, the next step, scales each cell's counts and logs them into a layer of their own. Nothing is transformed here.")))));
            } else if (tab.length) {
                node.append(this.logCard());
            } else {
                node.append(h("div.sm-setup-card", null, h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("database")),
                    h("div.sm-setup-row-text", null, h("strong", null, "Read as it is"),
                        h("span", null, "X, its layers and raw are kept as they are in the file. Nothing is transformed here.")))));
            }
            const cap = this.data.cap;
            const runs = this.data.rows.filter((r) => r.type === "xenium");
            if (cap && this.data.cells > cap && runs.length) {
                node.append(h("div.sm-setup-card.is-notice", null, h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("info")),
                    h("div.sm-setup-row-text", null, h("strong", null, n(this.data.cells) + " cells is over the Starter limit of " + n(cap)),
                        h("span", null, "Scimap Pro reads a Xenium run whole, so a run this size needs a license or a trial.")),
                    button("Add license", { class: "sm-btn-sm", onclick: () => this.ws.licenceDialog() }))));
            } else if (cap && this.data.cells > cap) {
                const sw = window.ScimapUi.toggle({ on: this.state.sample, label: "Sample " + n(cap) + " cells",
                    onChange: (on) => { this.state.sample = on; this.paintFoot(); } });
                node.append(h("div.sm-setup-card.is-notice", null, h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("info")),
                    h("div.sm-setup-row-text", null, h("strong", null, n(this.data.cells) + " cells is over the Starter limit of " + n(cap)),
                        h("span", null, "Work on a random sample of " + n(cap) + " cells (seed 0, recorded with the file), or add a license.")),
                    h("label.sm-setup-switch", null, sw.node, h("span", null, "Sample")))));
            }
            node.append(this.folderLine());
        }

        // Marker names, cleaned as Scimap Pro's reader reads them: one piece
        // of text removed from every name, the nuclear stains dropped.
        namesCard(common) {
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = cell.params || {};
            const strip = String(params.strip || "");
            const found = sharedAffix(common);
            const nuclear = common.filter((m) => NUCLEAR.test(m));
            const input = h("input.sm-input.sm-setup-strip", { value: strip, placeholder: found || "e.g. _cellMask",
                spellcheck: "false", "aria-label": "Text to remove from every marker name" });
            const preview = h("div.sm-setup-names");
            const paintPreview = (text) => {
                preview.innerHTML = "";
                const sample = common.filter((m) => !(params.drop_dna && NUCLEAR.test(m))).slice(0, 4);
                const after = common.map((m) => stripped(m, text));
                const clash = text && (after.some((x) => !x.trim()) || new Set(after).size !== after.length);
                sample.forEach((m) => preview.append(h("span.sm-setup-name", null,
                    h("code", null, m), text && stripped(m, text) !== m ? [h("span.sm-setup-arrow", null, "→"), h("code.is-after", null, stripped(m, text))] : null)));
                if (clash) preview.append(h("span.sm-setup-name.is-warn", null, icon("warning", "xs"), "Two names would become the same, or one empty."));
            };
            paintPreview(strip);
            input.addEventListener("input", () => paintPreview(input.value));
            input.addEventListener("change", () => {
                ctx.setParams(cell.id, { strip: input.value.trim() || null }, true);
                this.plan = null;
            });
            const suggest = found && found !== strip ? h("button.sm-btn-link", { type: "button", onclick: () => {
                ctx.setParams(cell.id, { strip: found }, true);
                setTimeout(() => this.paintStage(), 0);
            } }, "Remove “" + found + "”") : null;
            const card = h("div.sm-setup-card", null,
                h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("rename")),
                    h("div.sm-setup-row-text", null, h("strong", null, "Marker names"),
                        h("span", null, strip ? "“" + strip + "” is removed from every name."
                            : found ? "Every name ends or starts with “" + found + "”. Remove it to keep names short."
                                : "Remove text that every name repeats, such as a mask or statistic suffix."))),
                h("div.sm-setup-sub", null,
                    h("label.sm-setup-field", null, h("span", null, "Remove from every name"), input),
                    suggest, strip ? h("button.sm-btn-link.is-quiet", { type: "button", onclick: () => {
                        ctx.setParams(cell.id, { strip: null }, true);
                        setTimeout(() => this.paintStage(), 0);
                    } }, "Keep names as they are") : null),
                h("div.sm-setup-sub", null, preview));
            if (nuclear.length) {
                const sw = window.ScimapUi.toggle({ on: Boolean(params.drop_dna), label: "Drop the nuclear stains",
                    onChange: (on) => { ctx.setParams(cell.id, { drop_dna: on || null }, true); setTimeout(() => this.paintStage(), 0); } });
                card.append(h("div.sm-setup-sub.is-row", null,
                    h("div.sm-setup-row-text", null, h("strong", null, "Drop the nuclear stains"),
                        h("span", null, listWords(nuclear.slice(0, 4).map((m) => stripped(m, strip))) + (nuclear.length > 4 ? " and " + (nuclear.length - 4) + " more" : "") +
                            ". They outline nuclei rather than mark a cell type, and are often left out of clustering.")),
                    h("label.sm-setup-switch", null, sw.node, h("span", null, params.drop_dna ? "Dropped" : "Kept"))));
            }
            card.append(h("p.sm-setup-foot-note", null, icon("lock", "xs"), "Applied to the working file; the project keeps its column names."));
            return card;
        }

        logCard() {
            const cell = this.prepare;
            const ctx = this.ctx();
            const choice = this.logChoice();
            const values = new Set(this.tabular().map((r) => r.values).filter(Boolean));
            const why = values.size > 1 ? "The tables differ: some look logged already and some raw. Choose one for all of them."
                : values.has("logged") ? "These values look logged already, so log1p is off."
                    : values.has("scaled") ? "These values include negative numbers, so they were transformed already; log1p is off."
                        : values.has("raw") ? "These look like raw intensities, so log1p is on."
                            : "The values do not say; log1p is on, as Scimap Pro's reader does by default.";
            const sw = window.ScimapUi.toggle({ on: choice.on, label: "Log-transform the intensities",
                onChange: (on) => {
                    ctx.setParams(cell.id, { log: on }, true);
                    setTimeout(() => { this.plan = null; this.paintStage(); this.paintRail(); }, 0);
                } });
            const diagram = choice.on ? h("div.sm-setup-layers", null,
                h("div.sm-setup-layer", null, h("code", null, "raw"), h("span", null, "Original intensities, kept unchanged")),
                h("div.sm-setup-layer.is-main", null, h("code", null, "log"), h("span", null, "log1p values, saved as their own layer. The analysis reads this one."))) :
                h("div.sm-setup-layers", null,
                    h("div.sm-setup-layer.is-main", null, h("code", null, "X"), h("span", null, "The values as they are in the table")));
            return h("div.sm-setup-card", null,
                h("div.sm-setup-row", null,
                    h("span.sm-setup-row-icon", null, icon("sliders")),
                    h("div.sm-setup-row-text", null, h("strong", null, "Log-transform (log1p)"),
                        h("span", null, choice.chosen ? (choice.on ? "On, chosen by you." : "Off, chosen by you.") + " " + why.replace(/, so log1p is (on|off)\.|; log1p is (on|off)\./, ".") : why)),
                    h("label.sm-setup-switch", null, sw.node, h("span", null, choice.on ? "On" : "Off"))),
                diagram,
                h("p.sm-setup-foot-note", null, icon("lock", "xs"), "Your table file is not modified."),
                choice.chosen ? h("button.sm-btn-link.sm-setup-reset", { type: "button", onclick: () => {
                    ctx.setParams(cell.id, { log: null }, true);
                    setTimeout(() => { this.plan = null; this.paintStage(); }, 0);
                } }, "Decide from the values") : null);
        }

        folderLine() {
            const open = Boolean(this.state.advanced);
            const cell = this.prepare;
            const body = open ? h("div.sm-setup-more-body", null,
                h("div.sm-kv.is-wide", null, h("span.sm-kv-k", null, "Results folder"),
                    window.ScimapPrepare.folderBlock(cell, this.ctx(), this.data))) : null;
            return h("div.sm-setup-more", null,
                h("button.sm-advanced", { type: "button", "aria-expanded": String(open), onclick: () => { this.state.advanced = !open; this.paintStage(); } },
                    icon("chevR"), "Advanced"), body);
        }

        // -- 5. Review ----------------------------------------------------------------

        stepReview(node) {
            const d = this.data;
            this.head(node, "Ready to prepare", "Check the summary, then make the working file Scimap Pro analyzes.");
            const cell = this.prepare;
            if (cell && cell.state === "failed") {
                node.append(window.ScimapCells.failure(cell, this.ctx()));
            }
            const problems = this.problems();
            if (problems.length) {
                const box = h("div.sm-setup-problems", { role: "alert" });
                problems.forEach((p) => box.append(h("div.sm-setup-problem", null, icon("warning", "xs"), h("span", null, p.text),
                    p.licence ? h("button.sm-btn-link", { type: "button", onclick: () => this.ws.licenceDialog() }, "Add license")
                        : p.step !== "review" ? h("button.sm-btn-link", { type: "button", onclick: () => this.go(p.step, { group: this.groupIndex(p.group) }) }, "Fix") : null)));
                node.append(box);
            }
            const rows = d.rows || [];
            const tables = rows.filter((r) => r.has_table);
            const card = h("div.sm-setup-review");
            const line = (step, iconName, label, value) => card.append(h("div.sm-setup-review-row", null,
                h("span.sm-setup-review-icon", null, icon(iconName, "sm")),
                h("span.sm-setup-review-k", null, label),
                h("span.sm-setup-review-v", null, value),
                step ? h("button.sm-btn-link", { type: "button", onclick: () => this.go(step) }, "Edit") : h("span")));
            line("data", "table", "Data", rows.length === 1
                ? rows[0].project + " · " + (rows[0].kind || "") + (rows[0].cells ? " · " + plural(rows[0].cells, "cell") : "")
                : plural(rows.length, "project") + " · " + plural(d.cells || 0, "cell") + (d.context.kind === "dataset" ? " · dataset " + d.context.name : ""));
            if (tables.length) {
                const first = tables[0];
                const roles = ["cell_id", "x", "y", "image_id", "celltype"].filter((r) => first.roles && first.roles[r]).map((r) => ROLE_WORDS[r]);
                const markers = (d.markers && d.markers.common || []).length;
                const meta = (first.metadata || []).length;
                line("columns", "grid", "Columns", (roles.join(", ") || "No roles") + " · " + plural(markers, ANNDATA.includes(first.type) ? "feature" : "marker") +
                    (TABULAR.includes(first.type) ? " · " + plural(Math.max(0, meta - roles.length), "metadata column") : ""));
            }
            const sheet = d.samples || {};
            const cols = sheet.columns || [];
            if (cols.length) {
                const m = d.match || {};
                line("samples", "list", "Samples", plural(cols.length, "column") + (m.images ? " · " + m.matched + " of " + plural(m.images, "image") + " matched" : ""));
            } else {
                card.append(h("div.sm-setup-review-row", null,
                    h("span.sm-setup-review-icon", null, icon("list", "sm")),
                    h("span.sm-setup-review-k", null, "Samples"),
                    h("span.sm-setup-review-v.sm-muted", null, "None · optional"),
                    h("button.sm-btn-link", { type: "button", onclick: () => this.go("samples") }, "Add")));
            }
            let reading;
            if (this.counts()) reading = "Counts kept as they are; Normalize logs them later";
            else if (this.tabular().length) {
                const choice = this.logChoice();
                const params = (cell && cell.params) || {};
                const common = (d.markers && d.markers.common) || [];
                const kept = params.markers && params.markers.length ? params.markers.filter((x) => common.includes(x)).length : common.length;
                reading = (choice.on ? "log1p into a log layer, originals in raw" : "Values read as they are") +
                    (kept < common.length ? " · " + kept + " of " + common.length + " markers" : "") +
                    (params.strip ? " · “" + params.strip + "” removed from names" : "") +
                    (params.drop_dna ? " · nuclear stains dropped" : "");
            } else reading = "Read as it is";
            if (this.state.sample && d.cap) reading += " · a sample of " + n(d.cap) + " cells";
            line("preprocess", "sliders", "Preprocessing", reading);
            const out = h("span.sm-mono-text", null, this.plan ? tildePath(this.plan.path) : tildePath(d.results_dir || d.default_results_dir) + "/…");
            line("preprocess", "folder", "Output", out);
            node.append(card);
            if (!this.plan) {
                const folder = d.results_dir || d.default_results_dir;
                API.plan(this.nb.id, folder).then((a) => {
                    this.plan = a.plan;
                    if (this.state.step === "review" && !this.running && this.main) {
                        out.textContent = tildePath(this.plan.path);
                        const more = (this.plan.problems || []).length;
                        if (more) { this.paintStage(); this.paintFoot(); }
                    }
                }).catch(() => null);
            }
        }

        groupIndex(key) {
            const i = this.groups().findIndex((g) => g.key === key);
            return i < 0 ? undefined : i;
        }

        // -- running --------------------------------------------------------------

        stepRunning(node) {
            const cell = this.prepare || {};
            const job = cell.job || {};
            const d = this.data;
            const rows = (d.rows || []).filter((r) => r.has_table);
            this.head(node, "Preparing the data", "This runs on this computer. Your tables are not changed.");
            const stages = [];
            rows.forEach((r) => {
                if (r.type === "parquet") stages.push("Converting " + r.file + " to CSV for the reader");
                stages.push("Reading " + r.file);
            });
            if (rows.length > 1) stages.push("Joining the projects");
            else stages.push("Writing the working file");
            if (((d.samples || {}).columns || []).length) stages.push("Adding the sample metadata");
            stages.push("Asking Scimap Pro how to read it");
            const said = String(job.stage || "");
            let at = stages.findIndex((s) => said && (said === s || said.indexOf(s) === 0 || s.indexOf(said) === 0));
            if (at < 0) at = cell.state === "queued" ? -1 : 0;
            const list = h("ol.sm-setup-run");
            stages.forEach((s, i) => list.append(h("li.sm-setup-run-item" + (i < at ? ".is-done" : i === at ? ".is-current" : ""), null,
                h("span.sm-setup-run-mark", null, i < at ? icon("check", "xs") : i === at ? h("span.sm-spin") : null),
                h("span", null, s))));
            const started = job.started_at ? job.started_at * 1000 : Date.now();
            const clock = h("span.sm-muted");
            const tick = () => { clock.textContent = window.ScimapDom.clock((Date.now() - started) / 1000) + " elapsed"; };
            tick();
            this.ws.ctx().ticker("setup", () => { if (clock.isConnected) tick(); });
            node.append(h("div.sm-setup-card", null, cell.state === "queued" ? h("p.sm-muted", null, "Waiting for the step that is running…") : null, list),
                h("div.sm-setup-run-foot", null, clock, h("span.sm-spacer"),
                    button("Cancel", { icon: "stop", onclick: () => this.ws.cancel(cell.id) })));
        }
    }

    /** The drop area for cell tables. Desktop drops arrive as paths
     *  (browsePicker.js); a browser hands over the file's bytes, which core
     *  stages for a CSV or Parquet (`/upload_data_file`); an .h5ad is read
     *  where it is, so it is chosen with Browse. Returns {node, off}. */
    function dropArea(ws, onPaths, onBrowse, compact) {
        const label = h("span.sm-setup-drop-text");
        const zone = h("div.sm-setup-drop" + (compact ? ".is-compact" : ""), { "data-guide": "setup.drop" },
            h("span.sm-setup-drop-icon", null, icon("upload")),
            h("div.sm-setup-drop-body", null, label,
                h("span.sm-setup-drop-sub", null, "CSV, TSV, Parquet or .h5ad · it becomes a project in Plexora")));
        const busy = (name) => {
            zone.classList.toggle("is-busy", Boolean(name));
            label.innerHTML = "";
            if (name) label.append(h("span.sm-spin"), "Adding " + name + "…");
            else label.append("Drop a cell table here, or ", h("button.sm-btn-link", { type: "button", onclick: onBrowse }, "browse"));
        };
        busy(null);
        const take = (paths) => onPaths(paths, busy);
        if (window.PlexoraDesktop && typeof attachDropTarget === "function") {
            // eslint-disable-next-line no-undef
            const off = attachDropTarget(zone, {
                count: "many",
                accepts: (path, name) => (TABLE_NAME.test(name) || /\.zarr\/?$/i.test(name) ? true
                    : "Prepare takes cell tables. Use More ways to import for images, masks and runs."),
                hint: () => ({ label: "Add as a project", tone: "ok" }),
                onOver: (lit) => zone.classList.toggle("is-over", Boolean(lit)),
                onDrop: (paths) => take(Array.isArray(paths) ? paths : [paths]),
            });
            return { node: zone, off };
        }
        const over = (e) => {
            if (!e.dataTransfer || !Array.from(e.dataTransfer.types || []).includes("Files")) return;
            e.preventDefault();
            zone.classList.add("is-over");
        };
        zone.addEventListener("dragenter", over);
        zone.addEventListener("dragover", over);
        zone.addEventListener("dragleave", (e) => { if (!zone.contains(e.relatedTarget)) zone.classList.remove("is-over"); });
        zone.addEventListener("drop", async (e) => {
            e.preventDefault();
            zone.classList.remove("is-over");
            const files = Array.from((e.dataTransfer && e.dataTransfer.files) || []);
            const paths = [];
            for (const file of files) {
                if (/\.h5ad$/i.test(file.name)) { ws.toast(file.name + " is read where it is: choose it with browse."); continue; }
                if (!UPLOADABLE.test(file.name)) { ws.toast(file.name + " is not a cell table. Use More ways to import for images and runs."); continue; }
                if (file.size > UPLOAD_LIMIT) { ws.toast(file.name + " is larger than 512 MB: choose it with browse instead."); continue; }
                busy(file.name);
                try {
                    paths.push(await upload(ws, file));
                } catch (err) {
                    ws.toast("Could not take " + file.name + ". " + (err.message || ""));
                }
            }
            busy(null);
            if (paths.length) take(paths);
        });
        return { node: zone, off: () => {} };
    }

    async function pickTable() {
        const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
        if (!picker || typeof picker.pick !== "function") return null;
        const chosen = await picker.pick({ mode: "file", title: "Choose a cell table", accept: [".csv", ".tsv", ".txt", ".parquet", ".h5ad"] });
        return chosen ? (typeof chosen === "string" ? chosen : chosen.path || chosen[0]) : null;
    }

    async function upload(ws, file) {
        const form = new FormData();
        form.append("file", file);
        const root = ws.base.replace(/\/plugins\/scimap$/, "");
        // eslint-disable-next-line no-undef
        const target = typeof plexoraUrl === "function" ? plexoraUrl("upload_data_file") : root + "/upload_data_file";
        const response = await fetch(target, { method: "POST", body: form });
        let result = {};
        try { result = await response.json(); } catch (err) { /* said below */ }
        if (!response.ok || !result.path) throw new Error(result.error || "The upload was refused.");
        return result.path;
    }

    return { Setup, STEPS, dropArea, pickTable, remember };
})();
