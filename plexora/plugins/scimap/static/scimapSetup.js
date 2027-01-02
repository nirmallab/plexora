// Prepare data as a guided setup: a full page of steps (the data, its
// columns, how the values are read, a review) before the working AnnData is
// made, with Tissue pieces before Review once Prepare has found an image of
// more than one piece (it lands there right after such a run).
//
// Until the data is prepared the notebook is this page; afterwards the
// Prepare step's cog opens it again on Review. It opens on Columns, the first
// page after the data is chosen, even when every answer is already filled in
// (owner, 2026-12-14: a notebook opened from Segment & Quantify went straight
// to Review); on Data only when the data itself needs an answer.
//
// Nothing here is a copy: tables become Plexora projects, column answers are
// saved to the project (`api.update_project`, which tells open viewers), the
// samples sheet to the project or dataset. The workspace polls Plexora's
// records stamp and calls `refresh()` when something changed elsewhere.
//
// Every step is drawn from the same parts (scimapKit.js): a step head, cards,
// settings rows with the control on the right, and one footer with Back and
// Next in the same place on every step.
window.ScimapSetup = (function () {
    "use strict";
    const { h, icon, button, n, tildePath } = window.ScimapDom;
    const API = window.ScimapApi;
    const Kit = window.ScimapKit;
    const STEPS = [
        { id: "data", label: "Data" },
        { id: "columns", label: "Columns" },
        { id: "preprocess", label: "Preprocess" },
        // Shown once Prepare has read the data and found an image with more than one piece of tissue
        // (pieces.py): the pieces are found from where the cells sit, so not before.
        { id: "pieces", label: "Tissue pieces" },
        { id: "review", label: "Review" },
    ];
    const TABLE_NAME = /\.(csv|tsv|txt|parquet|pq|h5ad)$/i;
    const UPLOADABLE = /\.(csv|tsv|txt|parquet|pq)$/i;
    const UPLOAD_LIMIT = 512 * 1024 * 1024;
    // The roles the Columns step maps. No Cell type: a column of labels from another tool stays metadata
    // (scimapColumns.js ROLES), so Review lists only these four.
    const MAPPED = ["cell_id", "x", "y", "image_id"];
    const ROLE_WORDS = { cell_id: "Cell ID", x: "X", y: "Y", image_id: "Image ID" };
    const STORE_KEY = "plexora.scimap.setup.";

    /** A sample sheet compared by what it says: its columns, and each image's filled values (an emptied
     *  cell is the same as one never filled, so typing a value back reads as no change). */
    function sheetKey(sheet) {
        const cols = (sheet && sheet.columns) || [];
        const rows = (sheet && sheet.rows) || {};
        const kept = Object.keys(rows).sort().map((image) => [image, cols.map((c) => String((rows[image] || {})[c] ?? "").trim())])
            .filter(([, values]) => values.some(Boolean));
        return JSON.stringify([cols, kept]);
    }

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
        names.forEach((name) => { while (suffix && !name.endsWith(suffix)) suffix = suffix.slice(1); });
        const sep = /^[\s_:.\-|/]/;
        while (suffix && !sep.test(suffix)) suffix = suffix.slice(1);
        if (suffix.length >= 2 && ok((name) => name.slice(0, name.length - suffix.length))) return suffix;
        let prefix = names[0];
        names.forEach((name) => { while (prefix && !name.startsWith(prefix)) prefix = prefix.slice(0, -1); });
        while (prefix && !/[\s_:.\-|/]$/.test(prefix)) prefix = prefix.slice(0, -1);
        if (prefix.length >= 2 && ok((name) => name.slice(prefix.length))) return prefix;
        return "";
    }

    function stripped(name, text) {
        return text ? name.split(text).join("") : name;
    }
    const TABULAR = ["csv", "parquet"];
    // Read as they are by SCIMAP Pro's io.init: an AnnData, or a SpatialData store's table.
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

    function some(items, max) {
        return items.length <= max ? listWords(items) : items.slice(0, max).join(", ") + " and " + (items.length - max) + " more";
    }

    function clone(value) {
        return value === undefined ? undefined : JSON.parse(JSON.stringify(value));
    }

    // The Prepare settings an edit from Review can change on the cell itself.
    const PARAM_KEYS = ["markers", "strip", "drop_dna", "log", "rename"];

    class Setup {
        constructor(ws) {
            this.ws = ws;
            this.state = { step: null, seen: new Set(), drafts: {}, group: 0, sample: false, notice: null,
                picked: new Set(), samplesOpen: null, advanced: false, marked: null, afterRun: false };
            this.data = null;
            this.plan = null;
            this.board = null;
            this.saving = false;
            // Editing one section from Review: {step, snapshot}. The frame stays
            // (a breadcrumb in place of the steps, Cancel and Done in the
            // footer), and Cancel puts every value back as it was.
            this.editing = null;
        }

        get nb() { return this.ws.view.notebook; }
        get prepare() { return this.nb.cells.find((c) => c.tool === "prepare"); }
        ctx() { return this.ws.ctx(); }

        // -- mounting ------------------------------------------------------------

        mount(main, step) {
            this.main = main;
            this.col = h("div.sm-setup-col");
            this.top = h("header.sm-setup-top");
            this.rail = h("nav.sm-setup-rail", { "aria-label": "Setup steps" });
            this.stage = h("div.sm-setup-stage");
            this.foot = h("footer.sm-setup-foot");
            this.col.append(this.top, this.rail, this.stage, this.foot);
            main.append(this.col);
            // While editing, the footer says whether anything changed; the
            // controls save as they go, so it is asked again after each one
            // (and once more after the samples sheet's own short delay).
            const nudge = () => {
                if (!this.editing) return;
                clearTimeout(this.nudgeTimer);
                this.paintFoot();
                this.nudgeTimer = setTimeout(() => { if (this.editing && !this.saving) this.paintFoot(); }, 800);
            };
            this.col.addEventListener("input", nudge);
            this.col.addEventListener("change", nudge);
            this.col.addEventListener("click", (e) => { if (!e.target.closest(".sm-setup-foot")) setTimeout(nudge, 0); });
            // A refresh that waited for the typing to end (refresh) runs when the focus leaves the fields.
            this.col.addEventListener("focusout", () => {
                if (!this.refreshWaiting) return;
                setTimeout(() => { if (this.refreshWaiting && this.main && !this.typing()) this.refresh(); }, 0);
            });
            this.wanted = step === "samples" ? "data" : step || null;
            const samples = step === "samples";
            // On prepared data the sheet alone, with one Done: each edit is written into the data as it is made, so
            // walking through Columns, Preprocess and Prepare again to add a patient column did nothing.
            this.onlySamples = samples && this.prepared();
            if (samples) this.state.samplesOpen = true;
            this.toSamples = samples;
            if (this.data) this.start();
            else {
                // The title and the steps are drawn while the data loads, so the page does not move when it comes.
                this.paintTop();
                const list = h("ol.sm-setup-steps");
                const steps = STEPS.filter((x) => x.id !== "pieces");
                steps.forEach((x, i) => list.append(h("li.sm-setup-steps-item", null, h("button", { type: "button", disabled: true },
                    h("span.sm-setup-dot", { "aria-hidden": "true" }, String(i + 1)), h("span.sm-setup-steps-label", null, x.label)))));
                list.style.setProperty("--done", "0");
                list.style.setProperty("--n", String(steps.length));
                this.rail.append(list);
                this.stage.append(h("div.sm-setup-loading", null, h("span.sm-spin"), "Reading the data…"));
            }
            return this.load().then(() => { this.toSamples = samples; this.start(); });
        }

        unmount() {
            if (this.board) this.board.destroy();
            this.board = null;
            if (this.dropOff) this.dropOff();
            this.dropOff = null;
            if (window.ScimapUi) window.ScimapUi.close();
            clearTimeout(this.earlyTimer);
            this.main = null;
        }

        start() {
            if (!this.main || !this.data) return;
            const cell = this.prepare;
            this.running = Boolean(cell && (cell.state === "running" || cell.state === "queued"));
            if (!this.state.step) {
                this.editing = null;
                let asked = this.wanted || remembered(this.nb.id);
                if (asked === "samples") { asked = "data"; this.state.samplesOpen = this.toSamples = true; }
                this.state.step = this.visible().some((s) => s.id === asked) ? asked : this.firstStep();
                this.state.seen.add(this.state.step);
            }
            if (!this.onlySamples) remember(this.nb.id, this.state.step);
            this.paint();
        }

        async load() {
            // The look for tissue pieces is asked about with the data, so the steps are right from the start.
            const [answer] = await Promise.all([API.data(this.nb.id), this.pollEarly({ quiet: true })]);
            this.adoptData(answer.data);
            return this.data;
        }

        // -- tissue pieces before the first Prepare (server/piecesearly.py) -----------
        //
        // Looked for in the background as soon as the columns are settled; asked again after every change
        // (the server keys the look by the columns and the files, so an unchanged setup costs one stat per
        // table). While it runs the step shows a progress bar; the answer replaces it when it lands.

        /** Ask where the look stands, starting it when needed; polls on while it runs. */
        async pollEarly(opts) {
            const o = opts || {};
            if ((this.ws.view.working || {}).exists) { this.early = null; return; }
            if (this.earlyAsking) { this.earlyAgain = true; return; }
            this.earlyAsking = true;
            clearTimeout(this.earlyTimer);
            const before = this.early;
            try {
                this.early = await API.piecesEarly(this.nb.id);
            } catch (err) {
                this.early = { status: "failed", error: err.message };
            } finally {
                this.earlyAsking = false;
            }
            const busy = ["queued", "running"].includes(this.early.status);
            if (busy && this.main) this.earlyTimer = setTimeout(() => this.pollEarly(), 1000);
            if (this.earlyAgain) { this.earlyAgain = false; this.pollEarly(); }
            if (o.quiet || !this.main || !this.data || this.running) return;
            this.earlyChanged(before);
        }

        earlyChanged(before) {
            const was = before || {};
            const now = this.early || {};
            const same = was.status === now.status && JSON.stringify(was.pieces || null) === JSON.stringify(now.pieces || null);
            if (same && this.state.step === "pieces" && this.earlyBar) { this.earlyBar(now); return; }
            if (same) return;
            this.paintRail();
            if (this.state.step === "pieces" || this.state.step === "review") { this.paintStage(); }
            this.paintFoot();
        }

        /** Whether the look is under way (the step shows its progress). */
        earlyBusy() {
            return Boolean(this.early && ["queued", "running"].includes(this.early.status)) && !(this.ws.view.working || {}).exists;
        }

        adoptData(data) {
            this.data = data;
            this.plan = null;
            const names = new Set((data.rows || []).map((r) => r.project));
            this.state.picked.forEach((p) => { if (!names.has(p)) this.state.picked.delete(p); });
        }

        /** A field of the setup has the focus: the person is typing in it. */
        typing() {
            const a = document.activeElement;
            if (!this.col || !a || !this.col.contains(a)) return false;
            return /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName) || Boolean(a.isContentEditable);
        }

        // A record changed somewhere else in Plexora. Not while a field here has the focus: the repaint would
        // take the cell being edited away (owner, 2026-12-17); it runs once the focus leaves the fields.
        async refresh() {
            if (this.typing()) {
                this.refreshWaiting = true;
                return;
            }
            this.refreshWaiting = false;
            try {
                const answer = await API.data(this.nb.id);
                const edited = Object.keys(this.state.drafts).filter((k) => (this.state.drafts[k] || {}).dirty);
                if (edited.length && this.state.step === "columns") {
                    // The stamp moves with any record, this page's own saves and a project only opened among them
                    // (owner, 2027-01-02: choosing the image ID column said the data had changed). Only tables
                    // being edited here that read differently now are a change to ask about.
                    if (edited.every((k) => this.sameTables(k, answer.data))) { this.takeQuietly(answer.data); return; }
                    this.pendingData = answer.data;
                    this.state.notice = "This data changed in Plexora.";
                    this.paintFoot();
                    return;
                }
                this.adoptData(answer.data);
                this.state.drafts = {};
                this.paint();
            } catch (err) { /* the next tick tries again */ }
        }

        /** Whether the tables of a group being edited read the same in `data` as in what the page shows. */
        sameTables(key, data) {
            const group = this.groups().find((g) => g.key === key);
            if (!group) return false;
            const said = (r) => r && JSON.stringify([r.type, r.src, r.subset, r.columns, r.marker_names, r.metadata, r.roles,
                r.single_image, r.pixel_size, r.missing]);
            const now = new Map((data.rows || []).map((r) => [r.project, r]));
            return group.rows.every((r) => said(r) === said(now.get(r.project)));
        }

        /** Fresh data behind answers still being given: they stay, and the page is drawn again only when the
         *  tables listed changed. */
        takeQuietly(data) {
            const listed = () => JSON.stringify(this.groups().map((g) => [g.key, g.rows.map((r) => r.project)]));
            const before = listed(), open = (this.groups()[this.state.group] || {}).key;
            this.adoptData(data);
            this.state.notice = null;
            this.pendingData = null;
            if (listed() === before) { this.paintRail(); this.paintFoot(); return; }
            const at = this.groups().findIndex((g) => g.key === open);
            this.state.group = at < 0 ? 0 : at;
            this.paint();
        }

        // The notebook view changed (a run started, ended, a setting saved).
        update() {
            if (!this.main) return;
            const cell = this.prepare;
            if (cell && cell.state === "done" && this.running && (cell.run || {}).run_id !== this.runFrom) {
                this.running = false;
                // Prepare found images of more than one piece of tissue: asked here, before the notebook opens,
                // so every step measures the final images.
                const P = this.pieceInfo();
                if (P && !(P.missing || []).length && !P.answers_pending && !P.refused && (P.projects_missing || []).length) {
                    // Answered before Prepare and written by it: only the pieces' own viewer projects are left
                    // to make, which needs no question: made from the step the person is on (no jump to
                    // Tissue pieces and back).
                    this.state.afterRun = true;
                    this.finishPieces({ quiet: true });
                    return;
                }
                // Also when Prepare answered for the person: found in the file it made (the look before it was
                // skipped, or still running when they pressed Prepare) and given the preselected answer. Shown
                // once, so "pieces of one sample" is something they saw and kept, not a default nobody knew of.
                if (this.piecesOpen() || (P && !this.state.seen.has("pieces"))) {
                    this.state.afterRun = true;
                    this.state.step = "pieces";
                    this.state.seen.add("pieces");
                    remember(this.nb.id, "pieces");
                    this.paint("next");
                    return;
                }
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

        // -- what the data holds ----------------------------------------------------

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
            const show = this.pieceInfo() || this.earlyBusy() || this.state.step === "pieces";
            return show ? STEPS : STEPS.filter((s) => s.id !== "pieces");
        }

        /** The Tissue pieces question when an image holds more than one piece; else null. Before the first
         *  Prepare it is the background look's (piecesearly.py), after it the data card's `pieces` row
         *  (pieces.prepared). */
        pieceInfo() {
            if (!(this.ws.view.working || {}).exists) {
                const P = this.early && this.early.status === "done" ? this.early.pieces : null;
                return P && (P.multi || []).length ? P : null;
            }
            const card = this.ws.view.data_card;
            const row = card && (card.rows || []).find((r) => r.key === "pieces");
            const P = row && row.pieces;
            return P && (P.multi || []).length ? P : null;
        }

        /** Whether the pieces still want an answer or an Apply. */
        piecesOpen() {
            const P = this.pieceInfo();
            return Boolean(P && ((P.missing || []).length || P.pending));
        }

        groups() {
            const out = [];
            const byKey = new Map();
            this.tabular().forEach((r) => {
                // Same columns apart from the markers, answered alike: one mapping (server/data.py shape_key).
                const key = r.shape_key || r.header_key || r.project;
                if (!byKey.has(key)) {
                    const group = { key, rows: [] };
                    byKey.set(key, group);
                    out.push(group);
                }
                byKey.get(key).rows.push(r);
            });
            // AnnData files with the same columns, read the same way, are checked once (a page per file asked 43 times
            // of 43 images); so is one file split into a project per image.
            this.anndata().forEach((r) => {
                const roles = r.roles || {};
                const key = "ad:" + (r.type || "") + "|" + ((r.subset || {}).column ? r.src
                    : JSON.stringify([(r.metadata || []).slice().sort(), ["cell_id", "x", "y", "image_id"].map((k) => roles[k] || null), r.missing || []]));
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
                Boolean(r.single_image)]);
            const first = answer(group.rows[0]);
            return group.rows.filter((r) => answer(r) !== first).map((r) => r.project);
        }

        draftOf(group) {
            const first = group.rows[0];
            const saved = this.state.drafts[group.key];
            if (saved) return saved;
            return { markers: (first.marker_names || []).slice(), metadata: (first.metadata || []).slice(),
                // No image-ID column is "One image", as the board shows it: saving records that answer.
                roles: Object.assign({}, first.roles || {}), single_image: Boolean(first.single_image) || !(first.roles || {}).image_id,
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
                    " a .zarr store, which SCIMAP Pro reads with a license; Starter reads .h5ad, CSV and Parquet." });
            }
            const runs = rows.filter((r) => r.type === "xenium");
            if (runs.length && d.cap && d.cells > d.cap) {
                out.push({ step: "review", licence: true, text: "A Xenium run of " + n(d.cells) + " cells needs a license; Starter reads up to " + n(d.cap) + " cells." });
            }
            // Before the first Prepare: what the pieces are is decided before the data is made.
            const early = !(this.ws.view.working || {}).exists && this.pieceInfo();
            if (early && (early.missing || []).length) {
                out.push({ step: "pieces", text: "Say what the tissue pieces are in " + plural(early.missing.length, "image") + "." });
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
            if (step === "pieces") return this.piecesOpen();
            if (step === "columns") {
                return this.groups().some((g) => !g.anndata && (g.rows[0].suggested || []).length);
            }
            return false;
        }

        firstStep() {
            const order = this.visible().map((s) => s.id);
            if (this.needs("data") || !order.includes("columns")) return order.find((id) => id !== "review" && this.needs(id)) || "review";
            // Walked from the first page after the data is chosen, never straight to Review (owner, 2026-12-14).
            return "columns";
        }

        index(step) {
            return this.visible().findIndex((s) => s.id === step);
        }

        /** The markers that go into the file. `channels` are those chosen that
         *  mark no cell type, as SCIMAP Pro's own list names them (the server
         *  asks it: working.non_marker_channels), left out unless switched off. */
        markerCounts() {
            const params = (this.prepare && this.prepare.params) || {};
            const common = (this.data.markers && this.data.markers.common) || [];
            const named = new Set((this.data.markers && this.data.markers.channels) || []);
            const chosen = params.markers && params.markers.length ? params.markers.filter((m) => common.includes(m)) : common;
            const channels = chosen.filter((m) => named.has(m));
            // Unset: the server's default (on for a flat table, off for a table read as it is).
            const dropped = params.drop_dna === undefined || params.drop_dna === null
                ? (this.data.markers || {}).drop_default !== false : params.drop_dna !== false;
            const kept = dropped ? chosen.length - channels.length : chosen.length;
            // What the Markers picker offers: with DNA, AF and background left out they are not markers to
            // choose (owner, 2026-12-17: DNA was listed, and ticked, on Preprocess); the Left out chips say so.
            const offered = dropped ? common.filter((m) => !named.has(m)) : common;
            const picked = dropped ? chosen.filter((m) => !named.has(m)) : chosen;
            return { common, chosen, channels, named, kept, dropped, offered, picked };
        }

        // -- moving ----------------------------------------------------------------

        async go(step, opts) {
            const o = opts || {};
            if (o.samples) this.state.samplesOpen = this.toSamples = true;
            if (o.advanced) this.state.advanced = true;
            if (this.saving || !step) return;
            if (step === this.state.step) {
                if (o.samples || o.advanced) this.paintStage();
                return;
            }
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

        // -- editing one section from Review ------------------------------------------
        //
        // The same frame: the steps give way to "Review › Editing: Columns",
        // the step cross-fades in, and the footer holds Cancel and Done.
        // Columns answers are kept as drafts until Done; the Preprocess
        // choices and the samples sheet save as they change, so the snapshot
        // taken here is what Cancel writes back. Projects added or removed
        // are not part of it: they change at once, and the Data step says so.

        edit(step, opts) {
            if (this.running || this.saving || !step) return;
            const o = opts || {};
            if (this.editing) { this.go(step, o); return; }
            if (o.samples) this.state.samplesOpen = this.toSamples = true;
            if (o.advanced) this.state.advanced = true;
            if (typeof o.group === "number") this.state.group = o.group;
            const cell = this.prepare;
            this.editing = { step, snapshot: {
                drafts: clone(this.state.drafts), params: clone((cell && cell.params) || {}),
                resultsDir: this.nb.results_dir || "", samples: clone(this.data.samples || null),
                sample: this.state.sample, projects: (this.data.rows || []).map((r) => r.project),
            } };
            this.savedNote = null;
            this.state.step = step;
            this.state.seen.add(step);
            this.state.marked = null;
            remember(this.nb.id, step);
            this.paint("fade");
        }

        /** What changed since the edit began, as the Review rows it touches. */
        editChanges() {
            const out = new Set();
            if (!this.editing) return out;
            const s = this.editing.snapshot;
            const params = (this.prepare && this.prepare.params) || {};
            const same = (a, b) => JSON.stringify(a === undefined ? null : a) === JSON.stringify(b === undefined ? null : b);
            Object.entries(this.state.drafts).forEach(([key, d]) => {
                if (d && d.dirty && !same(d, (s.drafts || {})[key])) { out.add("mapping"); out.add("metadata"); out.add("markers"); }
            });
            if (!same(params.markers, s.params.markers)) out.add("markers");
            ["strip", "drop_dna", "log", "rename"].forEach((k) => { if (!same(params[k], s.params[k])) out.add("preprocessing"); });
            if (!same(params.drop_dna, s.params.drop_dna)) out.add("markers");
            if ((this.nb.results_dir || "") !== s.resultsDir) out.add("output");
            if (sheetKey(this.liveSamples()) !== sheetKey(s.samples)) out.add("samples");
            if (this.state.sample !== s.sample) out.add("preprocessing");
            if (!same((this.data.rows || []).map((r) => r.project), s.projects)) out.add("projects");
            return out;
        }

        /** The sample sheet as the person has it now: the sheet being typed into (it saves half a second
         *  later), else the saved one. */
        liveSamples() {
            const cell = this.prepare;
            const local = cell && this.ws.locals && this.ws.locals.get(cell.id);
            if (local && local.samples && local.samplesStamp === this.data.stamp) return local.samples;
            return this.data.samples || null;
        }

        /** Changes Cancel can put back (projects are not among them). */
        undoable() {
            const all = this.editChanges();
            all.delete("projects");
            return all;
        }

        cancelEdit(then) {
            if (!this.editing) { if (then) then(); return; }
            const changed = this.undoable();
            const leave = async () => {
                await this.restore(changed);
                this.leaveEdit(null);
                if (then) then();
            };
            if (!changed.size) { leave(); return; }
            const step = (STEPS.find((s) => s.id === this.editing.step) || {}).label || "this step";
            this.ws.dialog((close) => [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Discard your changes to " + step + "?"),
                    h("p", null, "Every value you changed here goes back to what it was."))),
                this.editChanges().has("projects")
                    ? h("div.sm-dialog-body", null, h("p", null, "Projects you added or removed stay as they are: they change as you go.")) : null,
                h("div.sm-dialog-foot", null, button("Keep editing", { onclick: close }),
                    button("Discard changes", { kind: "danger", onclick: () => { close(); leave(); } })),
            ], { alert: true, width: 440 });
        }

        async restore(changed) {
            const s = this.editing && this.editing.snapshot;
            if (!s || !changed.size) return;
            this.state.drafts = clone(s.drafts) || {};
            this.state.sample = s.sample;
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = (cell && cell.params) || {};
            const back = {};
            PARAM_KEYS.forEach((k) => {
                if (JSON.stringify(params[k] === undefined ? null : params[k]) !== JSON.stringify(s.params[k] === undefined ? null : s.params[k])) {
                    back[k] = s.params[k] === undefined ? null : s.params[k];
                }
            });
            try {
                if (cell && Object.keys(back).length) { ctx.setParams(cell.id, back, true); await this.ws.flush(); }
                if (changed.has("output") && s.resultsDir) await this.ws.setResultsDir(null, s.resultsDir);
                if (changed.has("samples")) {
                    // The sheet saves half a second after a keystroke: let it land first.
                    await new Promise((resolve) => setTimeout(resolve, 650));
                    const a = await API.saveSamples(this.nb.id, s.samples || { columns: [], rows: {} });
                    if (a.view) this.ws.apply(a.view);
                    const local = ctx.local(cell.id);
                    local.samples = null;
                }
                if (changed.has("markers") || changed.has("preprocessing") || changed.has("samples")) await this.load();
            } catch (err) {
                this.ws.toast("Could not put everything back: " + err.message);
            }
            this.plan = null;
        }

        async doneEdit() {
            if (!this.editing || this.saving) return;
            if (this.blocked()) return;
            if (this.state.step === "columns") {
                const ok = await this.saveColumns(true);
                if (!ok) return;
            }
            await this.ws.flush();
            this.leaveEdit(this.editChanges());
        }

        leaveEdit(changed) {
            this.editing = null;
            this.state.marked = changed && changed.size ? changed : null;
            this.state.step = "review";
            this.state.seen.add("review");
            remember(this.nb.id, "review");
            this.plan = null;
            this.paint("fade");
        }

        async next() {
            const order = this.visible().map((s) => s.id);
            const step = this.state.step;
            if (this.editing) return this.doneEdit();
            if (step === "review") return this.run();
            if (this.blocked()) return;
            if (step === "pieces" && this.state.afterRun) return this.finishPieces();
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
                const rows = this.data.rows || [];
                if (!rows.length || !rows.some((r) => r.has_table)) return "Add a cell table to continue";
                return "";
            }
            if (step === "columns") {
                const group = this.groups()[this.state.group];
                if (!group) return "";
                const draft = this.draftOf(group);
                const missing = draft.missing || [];
                if (missing.length) return "Choose the " + listWords(missing.map((m) => ROLE_WORDS[m] || m)) + " column";
            }
            if (step === "pieces" && this.earlyBusy()) return "Still looking for tissue pieces";
            if (step === "pieces" && (this.state.afterRun || !(this.ws.view.working || {}).exists)) {
                const P = this.pieceInfo();
                const k = P ? (P.missing || []).length : 0;
                if (k) return "Say what the pieces are in " + plural(k, "image");
                if (P && P.refused) return "These answers cannot be applied: see above";
            }
            return "";
        }

        /** Right after Prepare: apply the pieces' answers if they are not in the data yet (or make the viewer
         *  projects of pieces already split), then open the notebook. */
        async finishPieces(o = {}) {
            if (this.saving) return;
            const P = this.pieceInfo();
            if (this.piecesOpen() || (P && (P.projects_missing || []).length)) {
                this.saving = true;
                // Right after the run, without a question: the run screen stays up through this last stage, so
                // no other step flashes by before the notebook opens.
                this.finishing = Boolean(o.quiet);
                if (this.finishing) this.paint();
                else this.paintFoot("Applying the tissue pieces…");
                let ok = false;
                try {
                    const a = await API.pieces(this.nb.id, { answers: P.answers || {}, apply: true });
                    if (a.view) this.ws.apply(a.view);
                    ok = true;
                } catch (err) {
                    this.ws.toast((err && err.message) || "The tissue pieces could not be applied.");
                    this.state.step = "pieces";
                    return;
                } finally {
                    this.saving = false;
                    this.finishing = false;
                    if (this.main && !ok) this.paint();
                    else if (this.main && !o.quiet) { this.paintStage(); this.paintFoot(); }
                }
            }
            this.state.afterRun = false;
            this.ws.closeSetup({ done: true });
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
                    this.adoptData(answer.data);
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
            if (this.editing) { this.cancelEdit(() => this.ws.closeSetup()); return; }
            if (this.state.step === "columns" && Object.values(this.state.drafts).some((d) => d && d.dirty)) {
                this.saveColumns(false).then((ok) => { if (ok) this.ws.closeSetup(); });
                return;
            }
            this.ws.closeSetup();
        }

        /** The checks Review shows: the setup's own problems, then the
         *  prepared data's report when there is one. */
        checks() {
            const report = this.prepared() ? this.ws.view.checks : null;
            const own = window.ScimapChecks.fromProblems(this.problems());
            return Object.assign({}, report || {}, { issues: own.concat((report && report.issues) || []) });
        }

        /** Whether Prepare has made the data: an in-place AnnData has a
         *  working file before it runs, but no report worth showing yet. */
        prepared() {
            const cell = this.prepare;
            return Boolean((this.ws.view.working || {}).exists && cell && cell.run && cell.run.status === "done");
        }

        blockers() {
            return window.ScimapChecks.blocking(this.checks().issues);
        }

        run() {
            if (this.problems().length || this.blockers().length) return;
            const cell = this.prepare;
            if (!cell) return;
            const body = {};
            if (this.state.sample && this.data.cap) body.sample = this.data.cap;
            this.state.marked = null;
            this.state.refused = null;
            this.runFrom = cell.run && cell.run.run_id;
            const P = this.pieceInfo();
            this.runPieces = P ? (Object.values(P.answers || {}).includes("separate") ? "split" : "found") : null;
            this.runAt = -1;
            this.runStarted = null;
            this.running = true;
            this.paint();
            this.ws.run(cell.id, body);
        }

        /** The server refused Prepare (UX-R5-11): back to Review, where the
         *  refusal and its buttons are shown in place of the running clock. */
        refused(err) {
            this.running = false;
            this.state.refused = err || null;
            this.state.step = "review";
            if (this.main && this.data) this.paint();
        }

        key(e) {
            if (!this.main) return false;
            if (document.querySelector(".sm-menu, .sm-vpick, .sm-ui-pop, .sm-dialog, dialog[open]")) return false;
            const tag = (e.target && e.target.tagName) || "";
            const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(tag) || Boolean(e.target && e.target.isContentEditable);
            if (e.key === "Escape" && !typing) { e.preventDefault(); if (this.editing) this.cancelEdit(); else this.close(); return true; }
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && this.state.step === "review" && !this.running) {
                e.preventDefault();
                this.run();
                return true;
            }
            if (e.key === "Enter" && !e.metaKey && !e.ctrlKey && !e.altKey && !e.shiftKey && !typing &&
                !/^(BUTTON|A)$/.test(tag) && !this.running && this.state.step !== "review") {
                e.preventDefault();
                if (this.onlySamples) this.close();
                else this.next();
                return true;
            }
            return false;
        }

        // -- the frame: header, steps, footer ------------------------------------------

        paint(dir) {
            if (!this.main || !this.data) return;
            // No table to map or preprocess: only the first page has anything to do.
            if (!this.editing && !this.onlySamples && this.state.step && !(this.data.rows || []).some((r) => r.has_table)) this.state.step = "data";
            this.paintTop();
            this.paintRail();
            this.paintStage(dir);
            this.paintFoot();
            // Columns being edited are not saved yet: the look waits for them rather than read stale ones.
            const editing = this.state.step === "columns" && Object.values(this.state.drafts).some((d) => d && d.dirty);
            if (!editing && !this.running) this.pollEarly();
        }

        paintTop() {
            if (!this.top) return;
            const context = this.nb.context;
            // Prepared, not "a working file exists": an AnnData used in place has one before it is prepared.
            const again = this.prepared();
            this.top.innerHTML = "";
            if (this.onlySamples) {
                this.top.append(Kit.tile("list"),
                    h("div.sm-setup-heading", null, h("h1", null, "Sample details"),
                        h("p", null, "One row per image: its patient, treatment group, outcome or anything else to compare by.")),
                    h("button.sm-icon-btn.sm-setup-x", { type: "button", "aria-label": "Close sample details", "data-tooltip": "Close  Esc",
                        onclick: () => this.close() }, icon("x")));
                return;
            }
            this.top.append(
                Kit.tile("layers"),
                h("div.sm-setup-heading", null,
                    h("h1", null, "Prepare data"),
                    h("p", null, again ? "Change how the data is read, then prepare it again. Steps you ran stay until you rerun them."
                        : "Turn " + (context.kind === "dataset" ? "your tables" : "your table") + " into the file SCIMAP Pro analyzes.")),
                h("button.sm-icon-btn.sm-setup-x", { type: "button", "aria-label": "Close setup", "data-tooltip": "Close  Esc",
                    onclick: () => this.close() }, icon("x")));
        }

        paintRail() {
            this.rail.classList.toggle("is-editing", Boolean(this.editing));
            this.rail.hidden = Boolean(this.onlySamples);
            if (this.onlySamples) { this.rail.innerHTML = ""; return; }
            if (this.editing) {
                const label = (STEPS.find((s) => s.id === this.state.step) || {}).label || "";
                this.rail.innerHTML = "";
                this.rail.append(h("div.sm-setup-crumbs", null,
                    h("button.sm-setup-crumb", { type: "button", "data-tooltip": "Back to Review  Esc", onclick: () => this.cancelEdit() },
                        icon("chevL", "xs"), h("span", null, "Review")),
                    h("span.sm-setup-crumb-sep", { "aria-hidden": "true" }, "›"),
                    h("span.sm-setup-crumb-here", { "aria-current": "page" }, h("span.sm-muted", null, "Editing: "), label)));
                return;
            }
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
                        disabled: this.running || null,
                        // From Review, a step opens to be edited in place.
                        onclick: () => (this.state.step === "review" && s.id !== "review" ? this.edit(s.id) : this.go(s.id)) },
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
            if (window.ScimapUi) window.ScimapUi.close();
            const step = this.running || this.finishing ? "running" : this.state.step;
            const node = h("section.sm-setup-step", { "data-guide": "setup.step:" + step, "aria-live": "off" });
            try {
                ({ data: () => this.stepData(node), columns: () => this.stepColumns(node),
                    preprocess: () => this.stepPreprocess(node), pieces: () => this.stepPieces(node),
                    review: () => this.stepReview(node),
                    running: () => this.stepRunning(node) })[step]();
            } catch (err) {
                console.error(err); // eslint-disable-line no-console
                node.append(h("div.sm-failure", null, h("p", null, "This step could not be drawn: " + err.message)));
            }
            const old = this.stage.firstChild;
            if (dir === "fade" && old && !reduced()) {
                // Into an edit and back: the old step fades out where it stood
                // while the new one fades in, so the frame never moves.
                this.stage.querySelectorAll(".sm-setup-step.is-leaving").forEach((n) => n.remove());
                old.classList.add("is-leaving");
                old.style.top = (old.offsetTop) + "px";
                old.setAttribute("aria-hidden", "true");
                node.classList.add("is-enter", "is-fade");
                this.stage.append(node);
                requestAnimationFrame(() => requestAnimationFrame(() => node.classList.remove("is-enter")));
                setTimeout(() => old.remove(), 240);
                const main = this.main;
                if (main && main.scrollTop > 0 && !this.toSamples) main.scrollTo({ top: 0, behavior: "smooth" });
            } else if (dir && dir !== "fade" && old && !reduced()) {
                node.classList.add("is-enter", dir === "back" ? "is-from-left" : "is-from-right");
                this.stage.innerHTML = "";
                this.stage.append(node);
                requestAnimationFrame(() => requestAnimationFrame(() => node.classList.remove("is-enter")));
                const main = this.main;
                if (main && main.scrollTop > 0 && !this.toSamples) main.scrollTo({ top: 0, behavior: "smooth" });
            } else {
                this.stage.innerHTML = "";
                this.stage.append(node);
            }
            if (this.toSamples && step === "data") this.showSamples(node);
            this.toSamples = false;
        }

        /** Sample details asked for by name: the page stands at its sheet, below however many projects there are. */
        showSamples(node) {
            if (this.onlySamples) return; // the sheet is the whole page
            const card = node.querySelector('[data-guide="setup.step:samples"]');
            if (card) requestAnimationFrame(() => { if (card.isConnected) card.scrollIntoView({ block: "start" }); });
        }

        paintFoot(busyText) {
            if (!this.foot || !this.data) return;
            this.foot.innerHTML = "";
            if (this.running || this.finishing) {
                this.foot.classList.add("is-hidden");
                return;
            }
            this.foot.classList.remove("is-hidden");
            if (this.onlySamples) {
                this.foot.append(h("span.sm-setup-foot-back"), h("span.sm-spacer"),
                    h("span.sm-setup-note", { role: "status" }, h("span.sm-muted", null, "Saved as you go")),
                    h("button.sm-btn.sm-btn-primary.sm-setup-go", { type: "button", onclick: () => this.close() },
                        icon("check", "xs"), h("span", null, "Done")));
                return;
            }
            const step = this.state.step;
            this.foot.classList.toggle("is-editing", Boolean(this.editing));
            if (this.editing) {
                const why = busyText ? "" : this.blocked();
                const changed = this.undoable().size > 0;
                const note = h("span.sm-setup-note" + (why ? ".is-warn" : ""), { role: "status", "aria-live": "polite" });
                if (busyText) note.append(h("span.sm-spin"), busyText);
                else if (why) note.append(icon("warning", "xs"), why);
                else if (changed) note.append(h("span.sm-setup-dirty", { "aria-hidden": "true" }), "Changed · Done keeps it, Cancel puts it back");
                else note.append(h("span.sm-muted", null, "No changes yet"));
                this.foot.append(
                    h("button.sm-btn.sm-btn-quiet.sm-setup-foot-back", { type: "button", disabled: this.saving || null,
                        "data-tooltip": "Put back what changed here  Esc", onclick: () => this.cancelEdit() }, h("span", null, "Cancel")),
                    h("span.sm-spacer"), note,
                    h("button.sm-btn.sm-btn-primary.sm-setup-go", { type: "button", disabled: Boolean(why) || this.saving || null,
                        "data-tooltip": "Back to Review  ↵", onclick: () => this.doneEdit() }, icon("check", "xs"), h("span", null, "Done")));
                return;
            }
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
                        if (this.pendingData) this.adoptData(this.pendingData);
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
                note.append(icon("lock", "xs"), "Runs on this computer · " +
                    (this.plan && this.plan.mode === "in_place" ? "results are written into your file" : "your files are not changed"));
            }
            let primary;
            if (step === "review") {
                const problems = this.blockers();
                primary = h("button.sm-btn.sm-btn-primary.sm-setup-go", { type: "button", disabled: problems.length || this.saving || null,
                    "data-guide": "setup.run", "data-tooltip": problems.length ? problems[0].title : "Prepare data  ⌘↵",
                    onclick: () => this.run() }, icon("play", "xs"), h("span", null, "Prepare data"));
            } else {
                const groups = this.groups();
                const label = step === "columns" && this.state.group < groups.length - 1 ? "Next table"
                    : step === "pieces" && this.state.afterRun ? (this.piecesOpen() ? "Apply and open the notebook" : "Open the notebook")
                        : "Next";
                primary = h("button.sm-btn.sm-btn-primary.sm-setup-go", { type: "button", disabled: Boolean(why) || this.saving || null,
                    "data-guide": "setup.next", onclick: () => this.next() }, h("span", null, label), icon("chevR", "xs"));
            }
            this.foot.append(
                first ? h("span.sm-setup-foot-back") : h("button.sm-btn.sm-btn-quiet.sm-setup-foot-back", { type: "button", disabled: this.saving || null, onclick: () => this.back() },
                    icon("chevL", "xs"), h("span", null, "Back")),
                h("span.sm-spacer"), note, primary);
        }

        head(node, title, lede, extra) {
            node.append(h("div.sm-setup-step-head", null,
                h("div.sm-setup-step-title", null, h("h2", null, title), lede ? h("p", null, lede) : null),
                extra || null));
        }

        // -- 1. Data ------------------------------------------------------------------

        stepData(node) {
            const d = this.data;
            const rows = d.rows || [];
            if (this.onlySamples) { node.append(this.samplesFold()); return; }
            this.head(node, rows.length ? "Choose the data" : "Add your data",
                rows.length ? "Each table is a project in Plexora. Projects added here are analyzed together."
                    : "One row per cell, with its position and a column per marker.");
            if (this.state.split) node.append(this.splitCard());
            if (rows.length) {
                const card = this.noTableCard();
                if (card) node.append(card);
                node.append(this.projectsCard());
                // Said plainly: there is nothing to save here, and so nothing for Cancel to undo.
                node.append(h("p.sm-setup-asyougo", null, icon("info", "xs"), h("span", null,
                    "Projects are added and removed as you go; there is nothing to save." +
                    (this.editing ? " Cancel puts back the sample details, not the projects." : ""))));
                node.append(this.dropZone(true));
                node.append(this.samplesFold());
            } else {
                node.append(this.dropZone(false));
            }
        }

        /** Images with no cell table: the way to one, made here from the image. Null when every project has its table. */
        noTableCard() {
            const rows = this.data.rows || [];
            const bare = rows.filter((r) => !r.has_table);
            if (!bare.length) return null;
            const all = bare.length === rows.length;
            const title = all ? (rows.length === 1 ? "This image has no cell table yet" : "These images have no cell tables yet")
                : some(bare.map((r) => r.project), 3) + (bare.length === 1 ? " has" : " have") + " no cell table yet";
            const segments = this.data.segments;
            return Kit.card({ className: "is-notice" }, Kit.row({ icon: "image", title,
                desc: segments ? "Segment & Quantify makes one from the image: the cells, their positions and each marker."
                    : "Add the table your segmentation software wrote, one row per cell.",
                control: segments ? h("button.sm-btn.sm-btn-primary.sm-btn-sm", { type: "button",
                    onclick: () => { window.location.href = this.ws.viewerHref(bare[0].project, "tool=segquant"); } },
                h("span", null, bare.length === 1 ? "Make the cell table" : "Make the cell tables"), icon("chevR", "xs")) : null }));
        }

        importButtons() {
            return [
                h("button.sm-btn.sm-setup-option", { type: "button", onclick: (e) => this.addExisting(e.currentTarget),
                    "aria-haspopup": "dialog", "data-tooltip": "Projects already in Plexora" },
                icon("folder", "sm"), h("span", null, "Add existing projects…")),
                h("button.sm-btn.sm-setup-option", { type: "button", onclick: () => this.importMore(),
                    "data-tooltip": "Images, masks, vendor runs and remote files, through Plexora's import" },
                icon("plus", "sm"), h("span", null, "Import from Plexora…")),
            ];
        }

        projectsCard() {
            const d = this.data;
            const rows = d.rows || [];
            const picked = this.state.picked;
            const dataset = d.context.kind === "dataset";
            const removable = dataset && rows.length > 1;
            // Selecting is drawn in place (syncPicked): no row is rebuilt, nothing replays its entrance, the
            // list keeps its scroll, and the head swaps its buttons in a box of fixed size (owner, 2026-12-17:
            // "selecting samples for deletion triggers disruptive animations and layout shifts").
            const allBox = Kit.checkbox({ label: "Select every project", checked: picked.size === rows.length && rows.length > 0,
                mixed: picked.size > 0 && picked.size < rows.length,
                onChange: (on) => { if (on) rows.forEach((r) => picked.add(r.project)); else picked.clear(); this.syncPicked(); } });
            const count = h("span.sm-setup-picked");
            const remove = h("button.sm-btn.sm-btn-sm.is-danger", { type: "button",
                onclick: () => { if (picked.size) this.removeMany(Array.from(picked)); } }, icon("trash", "xs"), h("span", null, "Remove"));
            const selection = h("div.sm-setup-pickbar", { role: "group", "aria-label": "Selected projects" },
                count,
                h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", onclick: () => { picked.clear(); this.syncPicked(); } }, h("span", null, "Clear")),
                remove);
            const add = h("button.sm-btn.sm-btn-sm.sm-setup-addbtn", { type: "button", "aria-haspopup": "dialog", onclick: (e) => this.addExisting(e.currentTarget) },
                icon("plus", "xs"), h("span", null, "Add projects"));
            const ready = rows.filter((r) => r.has_table && r.supported && !(r.missing || []).length).length;
            const desc = plural(d.cells || 0, "cell") + " · " + (ready === rows.length ? "all ready" : ready + " of " + rows.length + " ready");
            const list = h("div.sm-setup-plist", { role: "table", "aria-label": "Projects" },
                h("div.sm-setup-prow.is-head", { role: "row" },
                    h("span", { role: "columnheader" }, rows.length > 1 ? allBox.node : null),
                    h("span", { role: "columnheader" }, "Project"),
                    h("span.is-type", { role: "columnheader" }, "Type"),
                    h("span.is-num", { role: "columnheader" }, "Cells"),
                    h("span.is-num", { role: "columnheader" }, "Markers"),
                    h("span", { role: "columnheader" }, "Status"),
                    h("span", { role: "columnheader" })));
            this.pickRows = new Map();
            rows.forEach((r) => list.append(this.projectRow(r, rows.length > 1)));
            this.pickView = { allBox, count, remove, selection, add, rows, removable };
            const card = Kit.card({ title: rows.length === 1 ? "Project" : "Projects", count: rows.length > 1 ? rows.length : null, desc,
                actions: [h("div.sm-setup-headbox", null, add, selection)], className: "is-projects" },
            dataset && rows.length > 1 ? this.datasetLine() : null, list);
            this.syncPicked();
            return card;
        }

        /** The selection, drawn onto the rows and the head that are already on the page. */
        syncPicked() {
            const v = this.pickView;
            if (!v) return;
            const picked = this.state.picked;
            const total = v.rows.length;
            v.allBox.set(picked.size === total && total > 0 ? true : picked.size ? "mixed" : false);
            this.pickRows.forEach((entry, project) => {
                const on = picked.has(project);
                entry.row.classList.toggle("is-selected", on);
                if (entry.box) entry.box.set(on);
            });
            const any = picked.size > 0;
            v.selection.hidden = !any;
            v.add.hidden = any;
            v.count.textContent = plural(picked.size, "project") + " selected";
            const tooMany = picked.size >= total;
            v.remove.disabled = !v.removable || tooMany;
            v.remove.setAttribute("data-tooltip", !v.removable ? "A notebook of one project keeps it"
                : tooMany ? "Keep at least one project" : "Remove from this analysis; the projects stay in Plexora");
        }

        projectRow(r, selectable) {
            const on = this.state.picked.has(r.project);
            let status;
            if (!r.has_table) status = Kit.pill("warn", "No cell table", "warning");
            else if (!r.supported) status = Kit.pill("warn", r.status, "warning");
            else if ((r.missing || []).length) status = Kit.pill("warn", "Columns needed", "warning");
            else if ((r.suggested || []).length && TABULAR.includes(r.type)) status = Kit.pill("todo", "Check columns");
            else status = Kit.pill("ok", "Ready", "check");
            const dataset = this.data.context.kind === "dataset" && this.data.rows.length > 1;
            const more = h("button.sm-icon-btn.sm-icon-btn-sm", { type: "button", "aria-label": "More for " + r.project, "aria-haspopup": "menu",
                onclick: (e) => { e.stopPropagation(); this.ws.menu(e.currentTarget, [
                    { label: "View in tissue", icon: "tv", onSelect: () => { window.location.href = this.ws.viewerHref(r.project); } },
                    r.has_table ? null : { label: "Import a table into " + r.project + "…", icon: "upload", onSelect: () => this.importInto(r.project) },
                    r.has_table && TABULAR.includes(r.type) ? { label: "Replace the table file…", icon: "swap", onSelect: () => this.replaceTable(r.project) } : null,
                    { sep: true },
                    { label: "Remove from this analysis", icon: "trash", disabled: !dataset, onSelect: () => this.removeMany([r.project]) },
                ].filter(Boolean)); } }, icon("dots"));
            const check = selectable ? Kit.checkbox({ checked: on, label: "Select " + r.project, onChange: (v) => {
                if (v) this.state.picked.add(r.project); else this.state.picked.delete(r.project);
                this.syncPicked();
            } }) : null;
            const box = check ? check.node : h("span");
            const kind = r.type === "xenium" ? "grid" : ANNDATA.includes(r.type) ? "database" : "fileTable";
            const row = h("div.sm-setup-prow" + (on ? ".is-selected" : ""), { role: "row", "data-project": r.project },
                box,
                h("span.sm-setup-pname", { role: "cell" }, h("span.sm-setup-picon", null, icon(kind, "sm")),
                    h("span.sm-setup-ptext", null, h("strong", { title: r.project }, r.project),
                        h("span", { title: r.src || "" }, r.file || (r.has_table ? "" : "No table")))),
                h("span.is-type", { role: "cell" }, r.has_table ? h("span.sm-setup-kind", null, r.kind) : h("span.sm-muted", null, "—")),
                h("span.is-num", { role: "cell" }, r.cells !== null && r.cells !== undefined && r.has_table ? n(r.cells) : "—"),
                h("span.is-num", { role: "cell" }, r.has_table ? n(r.markers) : "—"),
                h("span", { role: "cell" }, status),
                h("span.is-more", { role: "cell" }, more));
            if (selectable) {
                row.addEventListener("click", (e) => {
                    if (e.target.closest("button, a")) return;
                    if (this.state.picked.has(r.project)) this.state.picked.delete(r.project); else this.state.picked.add(r.project);
                    this.syncPicked();
                });
            }
            if (this.pickRows) this.pickRows.set(r.project, { row, box: check });
            return row;
        }

        dropZone(compact) {
            const area = dropArea(this.ws, (paths, busy) => this.addPaths(paths, busy), () => this.browse(), compact, this.importButtons());
            this.dropOff = area.off;
            return area.node;
        }

        samplesFold() {
            const sheet = this.data.samples || {};
            const cols = sheet.columns || [];
            const m = this.data.match || {};
            const open = this.state.samplesOpen === null ? false : this.state.samplesOpen;
            const hintOf = (columns, match) => columns.length ? plural(columns.length, "column")
                + (match && match.images ? " · " + match.matched + " of " + plural(match.images, "image") + " matched" : "")
                : "Optional · patient, condition or any detail per image";
            const hint = hintOf(cols, m);
            let foldNode = null;   // set once the fold exists: its content may be drawn while it is made
            const fold = Kit.fold({ label: "Sample details", hint, open, attrs: { "data-guide": "setup.samples" },
                onToggle: (v) => { this.state.samplesOpen = v; },
                content: () => {
                    const cell = this.prepare;
                    const ctx = this.ctx();
                    const local = ctx.local(cell.id);
                    local.data = this.data;
                    return h("div.sm-setup-samples", null,
                        h("p.sm-setup-small", null, "One row per image. Needed later to compare groups."),
                        window.ScimapPrepare.samplesBlock(cell, ctx, this.data, (fresh) => {
                            if (!fresh) return this.load().then(() => this.paintStage());
                            this.data = fresh;
                            this.paintStage();
                            return Promise.resolve();
                        }, (table, match) => {
                            // The sheet draws itself in place: the fold's line follows it.
                            const line = foldNode && foldNode.querySelector(".sm-kit-fold-hint");
                            if (line) line.textContent = hintOf(table.columns || [], match || this.data.match);
                        }));
                } });
            foldNode = fold.node;
            // The guide's "Describe the samples" points here.
            return h("section.sm-kit-card.is-fold", { "data-guide": "setup.step:samples" }, fold.node);
        }

        // A table of several images: a Plexora project is one image, so it
        // becomes one project per image, analyzed together.
        splitCard() {
            const split = this.state.split;
            const columns = Object.keys(split.images || {});
            let column = split.column || columns[0];
            const values = () => (split.images[column] || []);
            const text = h("span");
            const go = h("button.sm-btn.sm-btn-primary.sm-btn-sm", { type: "button", onclick: () => this.addPaths([split.path], null, column) }, h("span"));
            const paintText = () => {
                const v = values();
                text.textContent = v.length + " images in " + column + ": " + some(v, 5) + ". Each becomes its own project, analyzed together.";
                go.querySelector("span").textContent = "Make " + v.length + " projects";
            };
            const pick = columns.length > 1 ? Kit.select({ value: column, items: columns.map((c) => ({ value: c, label: c })),
                title: "Image column", noun: "columns", label: "Column that names the image", mono: true,
                onChange: (v) => { column = v; paintText(); } }) : null;
            paintText();
            return Kit.card({ className: "is-notice" },
                Kit.row({ icon: "layers", title: split.name + " holds several images", desc: text,
                    control: h("div.sm-setup-inline", null, pick ? pick.node : null, go,
                        h("button.sm-btn.sm-btn-sm.sm-btn-quiet", { type: "button", onclick: () => { this.state.split = null; this.paintStage(); } }, h("span", null, "Cancel"))) }));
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
                    this.adoptData(answer.data);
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

        /** Projects already in Plexora, chosen several at a time. */
        addExisting(anchor) {
            const ui = window.ScimapUi;
            const available = this.data.available || [];
            const picked = new Set();
            const context = this.data.context;
            const search = Kit.input({ icon: "search", placeholder: "Search projects", label: "Search projects", clearable: true });
            const list = h("div.sm-setup-addp-list", { role: "listbox", "aria-multiselectable": "true", "aria-label": "Projects" });
            const say = h("span.sm-setup-addp-say");
            const add = h("button.sm-btn.sm-btn-primary.sm-btn-sm", { type: "button", disabled: true, onclick: async () => {
                const names = Array.from(picked);
                ui.close();
                try {
                    const a = await API.editData(this.nb.id, { add: names });
                    this.ws.apply(a.view);
                    this.adoptData(a.data);
                    this.paint();
                    this.ws.toast(names.length === 1 ? "Added " + names[0] + "." : "Added " + names.length + " projects.");
                } catch (err) { this.ws.toast(err.message); }
            } }, h("span", null, "Add"));
            const paintFoot = () => {
                const count = picked.size;
                add.disabled = !count;
                add.querySelector("span").textContent = count ? "Add " + plural(count, "project") : "Add";
                say.textContent = count ? (context.kind === "dataset" ? "They join " + context.name : "Analyzed together with " + context.name) : "Choose projects to add";
            };
            const paint = () => {
                list.innerHTML = "";
                const q = search.input.value.trim().toLowerCase();
                const shown = available.filter((p) => !q || p.project.toLowerCase().includes(q));
                shown.forEach((p) => {
                    const on = picked.has(p.project);
                    const row = h("div.sm-setup-addp-item" + (on ? ".is-selected" : "") + (p.has_table ? "" : ".is-off"), {
                        role: "option", "aria-selected": String(on), "aria-disabled": p.has_table ? null : "true" },
                    Kit.checkbox({ checked: on, passive: true, tabindex: "-1", disabled: !p.has_table }).node,
                    h("span.sm-setup-addp-name", null, h("strong", null, p.project), p.dataset ? h("span", null, "in " + p.dataset) : null),
                    h("span.sm-setup-addp-meta", null, p.has_table ? (p.cells !== null && p.cells !== undefined ? n(p.cells) + " cells" : p.type || "") : "No cell table"));
                    if (p.has_table) row.addEventListener("click", () => {
                        if (picked.has(p.project)) picked.delete(p.project); else picked.add(p.project);
                        paint();
                        paintFoot();
                    });
                    list.append(row);
                });
                if (!shown.length) list.append(h("div.sm-setup-addp-empty", null, available.length ? "No project matches." : "Every project is already here."));
            };
            search.input.addEventListener("input", paint);
            const node = h("div.sm-setup-addp", { role: "dialog", "aria-label": "Add existing projects" },
                h("div.sm-setup-addp-head", null, h("strong", null, "Add existing projects"), h("span.sm-muted", null, n(available.length))),
                h("div.sm-setup-addp-search", null, search.node), list,
                h("div.sm-setup-addp-foot", null, say, h("span.sm-spacer"), add));
            const opened = ui.float(anchor, node, { width: 380, maxHeight: 460 });
            if (!opened) return;
            paint();
            paintFoot();
            setTimeout(() => search.input.focus(), 0);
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
                        this.adoptData(answer.data);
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

        /** Take projects out of the analysis; they stay in Plexora. One Undo puts them all back. */
        async removeMany(projects) {
            const gone = [];
            let answer = null;
            for (const project of projects) {
                try {
                    answer = await API.editData(this.nb.id, { remove: project });
                    gone.push(project);
                } catch (err) { this.ws.toast(err.message); break; }
            }
            if (!answer) return;
            this.ws.apply(answer.view);
            this.adoptData(answer.data);
            gone.forEach((p) => this.state.picked.delete(p));
            this.paint();
            this.ws.toast((gone.length === 1 ? gone[0] : plural(gone.length, "project")) + " left the analysis.", { label: "Undo", run: async () => {
                const back = await API.editData(this.nb.id, { add: gone });
                this.ws.apply(back.view);
                this.adoptData(back.data);
                this.paint();
            } });
        }

        datasetLine() {
            const context = this.data.context;
            const line = h("div.sm-setup-dataset");
            const show = () => {
                line.innerHTML = "";
                line.append(icon("layers", "sm"), h("span", null, "Analyzed together as the dataset ", h("strong", null, context.name)),
                    h("button.sm-btn-link", { type: "button", onclick: edit }, "Rename"));
            };
            const edit = () => {
                const field = Kit.input({ value: context.name, label: "Dataset name" });
                const input = field.input;
                let finished = false;
                const done = async (save) => {
                    if (finished) return;
                    finished = true;
                    const name = input.value.trim();
                    if (!save || !name || name === context.name) { show(); return; }
                    try {
                        const answer = await API.editData(this.nb.id, { rename: name });
                        this.ws.apply(answer.view);
                        this.adoptData(answer.data);
                        this.paint();
                    } catch (err) { this.ws.toast(err.message); show(); }
                };
                input.addEventListener("keydown", (e) => {
                    if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); done(true); }
                    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); done(false); }
                });
                input.addEventListener("blur", () => done(true));
                line.innerHTML = "";
                line.append(icon("layers", "sm"), h("span", null, "Dataset name"), field.node);
                setTimeout(() => { input.focus(); input.select(); }, 0);
            };
            show();
            return line;
        }

        // -- 2. Columns ---------------------------------------------------------------

        stepColumns(node) {
            const groups = this.groups();
            if (!groups.length) {
                this.head(node, "Map the columns", "Add a cell table first.");
                node.append(Kit.card({ className: "is-empty" }, h("div.sm-setup-blank", null,
                    h("p", null, "There is no table to read yet."),
                    h("button.sm-btn", { type: "button", onclick: () => this.go("data") }, icon("chevL", "xs"), h("span", null, "Back to Data")))));
                return;
            }
            if (this.state.group >= groups.length) this.state.group = 0;
            const group = groups[this.state.group];
            const first = group.rows[0];
            const names = group.rows.map((r) => r.project);
            const what = group.rows.length > 1 ? group.rows.length + " tables" : first.file;
            if (group.anndata && first.type === "xenium") {
                this.head(node, "Read from the Xenium run", "SCIMAP Pro's Xenium reader reads " + first.file + " itself; there is nothing to map.");
            } else if (group.anndata) {
                this.head(node, "Check how " + (new Set(group.rows.map((r) => r.src)).size > 1 ? "the " + group.rows.length + " tables are" : first.file + " is") + " read", "");
            } else {
                this.head(node, "Map the columns", group.rows.length > 1 ? "" : "Check the columns of " + what + ".");
            }
            if (groups.length > 1) {
                const tabs = h("div.sm-setup-groups", { role: "tablist", "aria-label": "Tables" });
                groups.forEach((g, i) => {
                    const missing = (this.draftOf(g).missing || []).length;
                    tabs.append(h("button.sm-setup-group" + (i === this.state.group ? ".is-on" : "") + (missing ? ".is-warn" : ""), {
                        type: "button", role: "tab", "aria-selected": String(i === this.state.group),
                        onclick: async () => {
                            if (i === this.state.group) return;
                            const was = this.state.group;
                            // While editing, every table's answers stay drafts until Done.
                            const ok = this.editing ? true : await this.saveColumns(false);
                            if (!ok) return;
                            this.state.group = i;
                            this.paint(i > was ? "next" : "back");
                        },
                    }, missing ? icon("warning", "xs") : icon(g.anndata ? "database" : "fileTable", "xs"),
                    h("span", null, g.rows[0].project + (g.rows.length > 1 ? " + " + (g.rows.length - 1) : ""))));
                });
                tabs.append(h("button.sm-btn.sm-btn-sm.sm-setup-forall", { type: "button",
                    "data-tooltip": "Use these columns for every table", onclick: () => this.useForAll() },
                icon("copy", "xs"), h("span", null, "Use for all")));
                node.append(tabs);
            }
            if (group.rows.length > 1) {
                const panels = new Set(group.rows.map((r) => (r.marker_names || []).join("\u0000"))).size;
                const every = group.rows.length === (group.anndata ? this.anndata() : this.tabular()).length;
                // "The 4 tables" is in an AnnData group's title already.
                if (!group.anndata || !every || panels > 1) node.append(h("p.sm-setup-applies", null, icon("copy", "xs"),
                    h("span", null, (every ? "Applies to all " + group.rows.length + " tables." : "Applies to " + some(names, 3) + ".")
                        + (panels > 1 ? " Each keeps its own markers." : ""))));
                // Their answers differ today: say whose are shown, and that
                // continuing gives the others the same.
                const differ = this.differing(group);
                if (differ.length && !this.state.drafts[group.key]) {
                    node.append(h("p.sm-setup-applies.is-warn", null, icon("warning", "xs"),
                        h("span", null, some(differ, 3) + " answered differently. Continuing gives " + (differ.length === 1 ? "it" : "them") + " these answers.")));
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
            node.append(this.pixelCard(group));
        }

        /** Give every other table the columns chosen on the one shown: cell ID, positions, image ID, and the side
         *  each shared column is on. What a table does not have stays as it was there, and is named. */
        useForAll() {
            const groups = this.groups(), from = groups[this.state.group];
            const mine = this.draftOf(from), roles = mine.roles || {};
            const lacks = [];
            let changed = 0;
            groups.forEach((g) => {
                if (g === from) return;
                const first = g.rows[0], was = this.draftOf(g);
                const has = new Set((g.anndata ? first.metadata : first.columns) || []);
                const next = Object.assign({}, was.roles), absent = [];
                const give = (keys) => {
                    const gone = keys.filter((k) => roles[k] && !has.has(roles[k]));
                    absent.push(...gone.map((k) => roles[k]));
                    if (!gone.length) keys.forEach((k) => { next[k] = roles[k] || null; });
                };
                if (roles.cell_id && first.type !== "xenium") give(["cell_id"]);
                // X and Y are one answer. None chosen on an AnnData table is its own positions, which another has too or not.
                if (roles.x && roles.y && first.type !== "xenium") give(["x", "y"]);
                // A file split into a project per image has its image column already. "One image" is an answer too.
                if (first.type !== "xenium" && !(first.subset || {}).column && (roles.image_id || from.anndata === g.anndata)) give(["image_id"]);
                const draft = Object.assign({}, was, { roles: next });
                if (!g.anndata) {
                    const named = new Set(["cell_id", "x", "y", "image_id"].map((k) => next[k]).filter(Boolean));
                    const toMarkers = new Set(from.anndata ? [] : mine.markers), toMeta = new Set(from.anndata ? [] : mine.metadata);
                    const marker = new Set((was.markers || []).filter((c) => !toMeta.has(c) && !named.has(c)));
                    (first.columns || []).forEach((c) => { if (toMarkers.has(c) && !named.has(c)) marker.add(c); });
                    draft.markers = (first.columns || []).filter((c) => marker.has(c));
                    draft.metadata = (first.columns || []).filter((c) => !marker.has(c));
                    draft.single_image = !next.image_id;
                    draft.missing = window.ScimapColumns.missingRoles(next);
                } else {
                    draft.missing = (first.missing || []).filter((m) => !next[m]);
                }
                if (mine.pixel_size && !was.pixel_size) draft.pixel_size = mine.pixel_size;
                if (absent.length) lacks.push(first.project + (g.rows.length > 1 ? " + " + (g.rows.length - 1) : "") + " has no " + listWords(absent));
                const said = (d) => JSON.stringify([d.roles, d.markers, d.metadata, d.single_image, d.pixel_size]);
                if (said(draft) === said(was)) return;
                this.state.drafts[g.key] = Object.assign(draft, { dirty: true });
                changed += g.rows.length;
            });
            this.paint();
            this.ws.toast([changed ? "Used for " + plural(changed, "more table") + "." : lacks.length ? "" : "Every table has these already.",
                lacks.length ? some(lacks, 3) + "." : ""].filter(Boolean).join(" "));
        }

        /** Pixel size, on the form itself: distances, radii and the scale bar read it. A project with an image
         *  takes it from the image, so it is shown, not asked. */
        pixelCard(group) {
            const first = group.rows[0];
            const draft = this.draftOf(group);
            if (first.image && first.pixel_size) {
                return Kit.card({ className: "is-pixel" }, Kit.row({ icon: "distance", title: "Pixel size",
                    desc: "Read from the image. Distances, radii and the scale bar use it.",
                    control: h("span.sm-setup-pixel-known", null, h("strong", null, String(first.pixel_size)),
                        h("span.sm-muted", null, " µm per pixel")) }));
            }
            const pixel = Kit.input({ value: draft.pixel_size ?? "", placeholder: "e.g. 0.325", label: "Pixel size, µm per pixel", className: "is-num" });
            pixel.input.inputMode = "decimal";
            pixel.input.addEventListener("change", () => {
                const v = pixel.input.value.trim();
                this.state.drafts[group.key] = Object.assign({}, this.draftOf(group), { pixel_size: v === "" ? null : v, dirty: true });
                this.paintFoot();
            });
            return Kit.card({ className: "is-pixel" }, Kit.row({ icon: "distance", title: "Pixel size",
                desc: "µm per pixel, when X and Y are in pixels. Distances, radii and the scale bar use it. Often 0.325 at 20×. Leave it empty if X and Y are already in µm.",
                control: h("div.sm-setup-inline", null, pixel.node, h("span.sm-muted", null, "µm")) }));
        }

        /** Point a project at a new cell table (its columns are read again). */
        async replaceTable(project) {
            const row = (this.data.rows || []).find((r) => r.project === project);
            const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
            if (!row || !picker || typeof picker.pick !== "function") return;
            const chosen = await picker.pick({ mode: "file", title: "Choose the new cell table", start: row.src });
            const path = chosen && (typeof chosen === "string" ? chosen : chosen.path || chosen[0]);
            if (!path) return;
            try {
                const answer = await API.editProject(this.nb.id, project, { table_src: path, projects: [project] });
                this.adoptData(answer.data);
                this.ws.apply(answer.view);
                this.paint();
                this.ws.toast(project + " reads " + String(path).split(/[\\/]/).pop() + " now.");
            } catch (err) { this.ws.toast(err.message); }
        }

        anndataColumns(group) {
            const first = group.rows[0];
            const fact = (text) => h("li", null, icon("check", "xs"), h("span", null, text));
            if (first.type === "xenium") {
                return Kit.card({ title: "What is read", desc: "Nothing to choose: the run says it all." },
                    h("ul.sm-setup-facts", null,
                        fact(plural(first.markers || 0, "feature") + " (genes and control probes) from the run's cell-feature matrix."),
                        fact("Cell positions in µm, cell and nucleus areas and transcript counts from its cells.parquet."),
                        fact("Each cell keeps its id in Plexora, so results are drawn on the right cells in the viewer.")));
            }
            const draft = this.draftOf(group);
            const obs = first.metadata || [];
            const set = (key, value) => {
                const roles = Object.assign({}, draft.roles, { [key]: value || null });
                const missing = (first.missing || []).filter((m) => !roles[m]);
                this.state.drafts[group.key] = Object.assign({}, this.draftOf(group), { roles, missing, dirty: true });
                draft.roles = roles;
                this.paintFoot();
            };
            const split = (first.subset || {}).column;
            const facts = h("ul.sm-setup-facts", null,
                fact(plural(first.markers || 0, "feature") + " and " + plural(obs.length, "column") + " of cell details."),
                split ? fact("Each project is one image of this file: " + some(group.rows.map((r) => (r.subset || {}).value).filter(Boolean), 5) + ", by " + split + ".") : null);
            const pickers = split ? [] : [["image_id", "Image ID", "One image"]];
            // X and Y always: the file may hold several position pairs (µm and pixels).
            // None: the file has no positions and is prepared for expression-only steps (owner, 2026-12-18).
            ["y", "x"].forEach((m) => pickers.unshift([m, ROLE_WORDS[m], (first.missing || []).includes(m) ? ""
                : first.no_positions ? "None (no spatial steps)" : "From the file"]));
            const grid = h("div.sm-cb-map.is-pairs");
            pickers.forEach(([key, label, empty]) => {
                const required = !empty;
                const pick = Kit.select({ value: draft.roles[key] || "", items: (required ? [] : [{ value: "", label: empty }]).concat(obs.map((c) => ({ value: c, label: c }))),
                    empty: empty || "Choose a column", title: label, noun: "columns", label, mono: true, onChange: (v) => set(key, v) });
                grid.append(h("div.sm-cb-field", null,
                    h("div.sm-cb-field-label", null, h("span.sm-cb-field-name", null, label), h("span.sm-spacer"),
                        h("span.sm-cb-req" + (required ? ".is-required" : ""), null, required ? "Required" : "Optional")),
                    pick.node));
            });
            return h("div.sm-setup-stack", null,
                Kit.card({ title: group.rows.length > 1 ? "What the files hold" : "What the file holds" }, facts),
                Kit.card({ title: "Column mapping" }, h("div.sm-kit-card-body", null, grid)),
                first.no_positions || this.counts() ? null : this.pixelCard(group));
        }

        // -- 3. Preprocess ------------------------------------------------------------

        logChoice() {
            const params = (this.prepare && this.prepare.params) || {};
            if (params.log !== undefined && params.log !== null) return { on: Boolean(params.log), chosen: true };
            // Tables on different scales: off until chosen, so turning it on is the answer the setup asks for.
            if (this.mixedScales()) return { on: false, chosen: false, mixed: true };
            const rows = this.tabular();
            const defaults = rows.map((r) => r.log_default).filter((v) => v !== null && v !== undefined);
            return { on: defaults.length ? defaults.every(Boolean) : true, chosen: false, mixed: new Set(defaults).size > 1 };
        }

        stepPreprocess(node) {
            const counts = this.counts();
            const tab = this.tabular();
            this.head(node, "Preprocess the values", counts ? "Counts are kept as they are; the next steps normalize them."
                : tab.length || this.mixedScales() ? "Choose where the results go, the markers to analyze and how the intensities are read."
                    : "Choose where the results go and the markers to analyze; the values are read as they are.");
            const common = (this.data.markers && this.data.markers.common) || [];
            const list = h("div.sm-setup-settings");
            this.countNodes = [];
            // Several tables whose marker names differ: what is matched, what to confirm, what is left out.
            const across = this.acrossRow();
            // `across` is null when the tables share every name: append() would write it as the text "null".
            if (tab.length && common.length && !counts) {
                list.append(...[this.markersRow(), across, this.namesRow(common), this.renameRow(common), this.nuclearRow()].filter(Boolean));
            } else if (common.length && !counts) {
                // An AnnData or SpatialData table: markers can be left out too; its values stay as they are.
                list.append(...[this.markersRow(), across, this.renameRow(common), this.nuclearRow()].filter(Boolean));
            } else if (across) {
                list.append(across);
            }
            if (counts) {
                list.append(Kit.row({ icon: "info", title: "Counts stay as they are",
                    desc: "Normalize, the next step, scales each cell's counts and logs them into a layer of their own. Nothing is transformed here." }));
            } else if (tab.length || this.mixedScales()) {
                list.append(this.logRow());
            } else {
                list.append(Kit.row({ icon: "database", title: "Read as it is",
                    desc: "X, its layers and raw keep their values. Nothing is transformed here; markers left out move to the cell metadata." }));
            }
            const cap = this.data.cap;
            const runs = this.data.rows.filter((r) => r.type === "xenium");
            if (cap && this.data.cells > cap && runs.length) {
                list.append(Kit.row({ icon: "info", className: "is-notice", title: n(this.data.cells) + " cells is over the Starter limit of " + n(cap),
                    desc: "SCIMAP Pro reads a Xenium run whole, so a run this size needs a license or a trial.",
                    control: h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => this.ws.licenceDialog() }, icon("key", "xs"), h("span", null, "Add license")) }));
            } else if (cap && this.data.cells > cap) {
                const sw = window.ScimapUi.toggle({ on: this.state.sample, label: "Work on a sample of " + n(cap) + " cells",
                    onChange: (on) => { this.state.sample = on; state.textContent = on ? "On" : "Off"; this.paintFoot(); } });
                const state = h("span.sm-setup-switch-text", null, this.state.sample ? "On" : "Off");
                list.append(Kit.row({ icon: "info", className: "is-notice", title: "Sample " + n(cap) + " cells",
                    desc: n(this.data.cells) + " cells is over the Starter limit. A random sample (seed 0, recorded with the file), or add a license.",
                    control: h("label.sm-setup-switch", null, sw.node, state) }));
            }
            // Where everything goes comes first: the working file is made there.
            node.append(this.folderFold(), list);
        }

        markersRow() {
            const cell = this.prepare;
            const ctx = this.ctx();
            const c = this.markerCounts();
            const text = h("span.sm-kit-select-text");
            const desc = h("span");
            const paint = () => {
                const now = this.markerCounts();
                text.textContent = now.picked.length === now.offered.length ? "All " + plural(now.offered.length, "marker")
                    : now.picked.length + " of " + plural(now.offered.length, "marker");
                // Markers not in every table are said on Marker names across tables, right below.
                desc.textContent = now.dropped && now.channels.length ? n(now.kept) + " analyzed after leaving out DNA, AF and background" : n(now.kept) + " analyzed";
            };
            const pick = h("button.sm-kit-select", { type: "button", "aria-haspopup": "listbox", "aria-label": "Markers to analyze",
                onclick: () => window.ScimapUi.pickList(pick, {
                    title: "Markers", noun: "markers", multiple: true, items: this.markerCounts().offered, value: this.markerCounts().picked,
                    onChange: (values, every) => {
                        ctx.setParams(cell.id, { markers: every || !values.length ? null : values }, true);
                        this.plan = null;
                        this.refreshCounts();
                    },
                }) }, icon("grid", "sm"), text, h("span.sm-kit-select-chev", null, icon("chevD", "xs")));
            paint();
            this.countNodes.push(paint);
            return Kit.row({ icon: "grid", title: "Markers", desc, control: pick });
        }

        refreshCounts() {
            (this.countNodes || []).forEach((fn) => fn());
            if (this.editing) setTimeout(() => this.paintFoot(), 0);
        }

        // SCIMAP Pro matches whole names, so which channels it names depends
        // on the text removed from every name: ask again once that is saved.
        async refreshChannels() {
            this.plan = null;
            try {
                await this.ws.flush();
                await this.load();
            } catch (err) { /* the list stays as it was */ }
            if (this.main && this.state.step === "preprocess") this.paintStage();
        }

        // Marker names, cleaned as SCIMAP Pro's reader reads them: one piece
        // of text removed from every name.
        namesRow(common) {
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = cell.params || {};
            const strip = String(params.strip || "");
            const found = sharedAffix(common);
            const field = Kit.input({ value: strip, placeholder: found ? found : "e.g. _cellMask", label: "Text to remove from every marker name", mono: true, clearable: true });
            const preview = h("div.sm-setup-names");
            const paintPreview = (text) => {
                preview.innerHTML = "";
                const after = common.map((m) => stripped(m, text));
                const clash = text && (after.some((x) => !x.trim()) || new Set(after).size !== after.length);
                const shown = common.slice(0, 6);
                shown.forEach((m) => {
                    const changed = text && stripped(m, text) !== m;
                    preview.append(h("span.sm-setup-name" + (changed ? ".is-changed" : ""), null,
                        changed ? [h("s", null, m), h("span.sm-setup-arrow", null, icon("arrowR", "xs")), h("code", null, stripped(m, text))] : h("code", null, m)));
                });
                if (common.length > shown.length) preview.append(h("span.sm-setup-name-more", null, "+" + (common.length - shown.length) + " more"));
                if (clash) preview.append(h("span.sm-setup-name-warn", null, icon("warning", "xs"), "Two names would become the same, or one empty."));
            };
            paintPreview(strip);
            field.input.addEventListener("input", () => paintPreview(field.input.value));
            field.input.addEventListener("change", () => {
                ctx.setParams(cell.id, { strip: field.input.value.trim() || null }, true);
                this.refreshChannels();
            });
            const suggest = found && found !== strip ? h("button.sm-setup-suggest", { type: "button", onclick: () => {
                ctx.setParams(cell.id, { strip: found }, true);
                this.refreshChannels();
            } }, icon("wand", "xs"), h("span", null, "Remove “", h("code", null, found), "”")) : null;
            return Kit.row({ icon: "rename", title: "Marker names", desc: "Remove text that every name repeats, such as a mask suffix.",
                control: field.node,
                below: h("div.sm-setup-below", null, suggest ? h("div.sm-setup-inline", null, suggest) : null, preview,
                    h("p.sm-setup-small", null, icon("lock", "xs"), "Renamed in the working file only; the project keeps its names.")) });
        }

        /** [[table name, new name]] of the renames saved on Prepare that name a marker of these tables. */
        renamed(common) {
            const rename = ((this.prepare && this.prepare.params) || {}).rename || {};
            return Object.entries(rename).filter(([old, now]) => common.includes(old) && now && now !== old);
        }

        // Marker names given by the scientist (server/models/marker_names.py):
        // a pasted list or mapping, a markers file, or one name at a time.
        // An .h5ad table is renamed in the file itself, the way the viewer's
        // channel-names dialog does it, so the viewer and its gates (which the
        // Gate step reads and writes) keep the same names as the notebook. A
        // CSV cannot be: its names are kept on Prepare as `rename` and changed
        // in the working file only (server/data.py apply_marker_rename).
        renameRow(common) {
            const params = (this.prepare && this.prepare.params) || {};
            const strip = String(params.strip || "");
            const pairs = this.renamed(common);
            const preview = h("div.sm-setup-names");
            pairs.slice(0, 6).forEach(([old, now]) => preview.append(h("span.sm-setup-name.is-changed", null,
                h("s", null, stripped(old, strip)), h("span.sm-setup-arrow", null, icon("arrowR", "xs")), h("code", null, now))));
            if (pairs.length > 6) preview.append(h("span.sm-setup-name-more", null, "+" + (pairs.length - 6) + " more"));
            const open = button(pairs.length ? "Edit names…" : "Rename…", { class: "sm-btn-sm", icon: "rename",
                onclick: () => this.renameDialog(common) });
            return Kit.row({ icon: "rename", title: "Rename markers",
                desc: pairs.length ? plural(pairs.length, "marker") + " renamed."
                    : "Paste a list or a mapping, load a markers file, or type new names one by one.",
                control: open,
                below: h("div.sm-setup-below", null, pairs.length ? preview : null,
                    h("p.sm-setup-small", null, icon("info", "xs"), this.tabular().length
                        ? "A CSV table is renamed in the working file only; gates set in the viewer on these markers do not follow."
                        : "Renamed in the .h5ad table itself, so the viewer and its gates use the new names too.")) });
        }

        renameDialog(common) {
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = cell.params || {};
            const strip = String(params.strip || "");
            const shown = (m) => stripped(m, strip);
            const c = this.markerCounts();
            // The markers Prepare analyses, for a list of only those names.
            const analysed = c.dropped ? c.chosen.filter((m) => !c.named.has(m)) : c.chosen;
            const draft = Object.assign({}, params.rename || {});
            const boxes = {};

            const text = h("textarea.sm-input.is-mono.sm-rename-paste", { rows: 4, spellcheck: "false",
                placeholder: "CD3\nCD4\nCD8a\n…   one name per marker, in order\n\nor a mapping:\nCD3_570 -> CD3\nKi67_488: Ki67\n{\"CD3_570\": \"CD3\"}" });
            const said = h("p.sm-rename-said", { hidden: true });
            // Sent as an upload only where no picker can name a path (it takes CSV, TSV and TXT).
            const fileInput = h("input", { type: "file", accept: ".csv,.tsv,.txt", hidden: true });

            const rows = h("div.sm-rename-rows");
            const count = h("span.sm-foot-note");
            const warn = h("p.sm-rename-warn", { hidden: true });
            // Where the names go, asked of the server as the dialog opens.
            const where = h("p.sm-setup-small.sm-rename-where", null, icon("info", "xs"), h("span", null, "…"));
            let targets = { files: [], working_only: [], shared: [] };
            let done = null;
            API.markerNames(this.nb.id, { text: "" }).then((answer) => {
                targets = answer;
                const said_ = [];
                if (answer.files.length) {
                    said_.push("Written into " + listWords(answer.files) + " itself, so the viewer and its gates use the new names. "
                        + "Prepare runs again afterwards.");
                }
                if (answer.shared.length) said_.push("The same file is also read by " + some(answer.shared, 3) + "; renamed there too.");
                if (answer.working_only.length) {
                    said_.push(some(answer.working_only, 3) + (answer.working_only.length === 1 ? " is a CSV table:" : " are CSV tables:")
                        + " renamed in the working file only; gates set in the viewer on these markers do not follow.");
                }
                where.lastChild.textContent = said_.join(" ");
                if (done && answer.files.length) done.lastChild.textContent = "Rename in the table";
            }).catch(() => { where.hidden = true; });

            const finalNames = () => common.map((m) => (boxes[m].value.trim() || shown(m)));
            const paintCount = () => {
                const changed = common.filter((m) => { const v = boxes[m].value.trim(); return v && v !== shown(m); });
                count.textContent = changed.length ? plural(changed.length, "marker") + " renamed" : "Nothing renamed yet";
                const names = finalNames();
                const twice = names.filter((x, i) => names.indexOf(x) !== i);
                warn.hidden = !twice.length;
                warn.textContent = twice.length ? "Two markers would be called " + Array.from(new Set(twice)).slice(0, 4).join(", ") + "." : "";
                if (done) done.disabled = Boolean(twice.length);
            };
            common.forEach((m) => {
                const box = h("input.sm-input.is-mono.sm-rename-box", { type: "text", spellcheck: "false",
                    placeholder: shown(m), "aria-label": "New name for " + shown(m), value: draft[m] || "" });
                box.addEventListener("input", () => {
                    box.classList.toggle("is-changed", Boolean(box.value.trim()) && box.value.trim() !== shown(m));
                    paintCount();
                });
                box.classList.toggle("is-changed", Boolean(box.value.trim()) && box.value.trim() !== shown(m));
                boxes[m] = box;
                rows.append(h("div.sm-rename-row", null, h("code.sm-rename-old", { title: m }, shown(m)),
                    h("span.sm-setup-arrow", null, icon("arrowR", "xs")), box));
            });

            const fill = (answer) => {
                const plan = answer.plan || {};
                let filled = 0;
                (plan.rows || []).forEach((row) => {
                    if (!row.new || !boxes[row.marker]) return;
                    boxes[row.marker].value = row.new === shown(row.marker) ? "" : row.new;
                    boxes[row.marker].dispatchEvent(new Event("input"));
                    filled += 1;
                });
                const how = answer.kind === "list" ? "a list of names" : answer.kind === "mapping" ? "a mapping" : "nothing";
                const lines = ["Read as " + how + ": " + plural(filled, "marker") + " filled in."]
                    .concat(plan.notes || []).concat(plan.problems || []);
                said.textContent = lines.join(" ");
                said.classList.toggle("is-problem", Boolean((plan.problems || []).length));
                said.hidden = false;
            };
            const ask = async (body) => {
                said.hidden = false;
                said.classList.remove("is-problem");
                said.textContent = "Reading…";
                try {
                    fill(await API.markerNames(this.nb.id, Object.assign({ analysed }, body)));
                } catch (err) {
                    said.textContent = err.message;
                    said.classList.add("is-problem");
                }
            };
            const loadFile = async () => {
                let path = null;
                const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
                if (picker && typeof picker.pick === "function") {
                    const chosen = await picker.pick({ title: "Choose a markers file",
                        accept: { files: [".csv", ".tsv", ".txt", ".xlsx", ".xlsm"] } });
                    path = chosen ? (typeof chosen === "string" ? chosen : chosen.path || chosen[0]) : null;
                    if (path) ask({ path });
                } else fileInput.click();
            };
            fileInput.addEventListener("change", async () => {
                const file = fileInput.files && fileInput.files[0];
                if (!file) return;
                try { ask({ path: await upload(this.ws, file) }); } catch (err) {
                    said.hidden = false;
                    said.textContent = err.message;
                    said.classList.add("is-problem");
                }
            });

            this.ws.dialog((close) => {
                done = button("Done", { kind: "primary", onclick: async () => {
                    const mapping = {};
                    common.forEach((m) => {
                        const v = boxes[m].value.trim();
                        if (v && v !== shown(m) && v !== m) mapping[m] = v;
                    });
                    if (!targets.files.length) {
                        ctx.setParams(cell.id, { rename: Object.keys(mapping).length ? mapping : null }, true);
                        close();
                        this.plan = null;
                        setTimeout(() => { if (this.main) { this.paintStage(); this.paintRail(); } }, 0);
                        return;
                    }
                    if (!Object.keys(mapping).length) { close(); return; }
                    done.disabled = true;
                    try {
                        await this.ws.flush();
                        const answer = await API.applyMarkerNames(this.nb.id, mapping);
                        close();
                        this.ws.apply(answer.view);
                        this.plan = null;
                        await this.load();
                        this.paint();
                        this.ws.toast(plural(answer.renamed, "marker") + " renamed"
                            + (answer.written.length ? " in " + listWords(answer.written) : "") + ". Prepare again to use the new names.");
                    } catch (err) {
                        done.disabled = false;
                        said.hidden = false;
                        said.textContent = err.message;
                        said.classList.add("is-problem");
                    }
                } });
                paintCount();
                return [
                    h("div.sm-dialog-head", null,
                        h("div", null, h("h1", null, "Rename markers"),
                            h("p", null, "Paste names, load a markers file, or type a new name beside any marker. A list goes in table order; "
                                + "a list as long as the full panel is matched through it, so markers left out are skipped.")),
                        window.ScimapDom.iconButton("x", "Close", close)),
                    h("div.sm-dialog-body", null,
                        h("div.sm-rename-input", null, text,
                            h("div.sm-rename-actions", null,
                                button("Fill in the names", { icon: "wand", onclick: () => ask({ text: text.value }) }),
                                button("Load a file…", { icon: "file", onclick: loadFile }), fileInput)),
                        said,
                        rows, warn, where),
                    h("div.sm-dialog-foot", null, icon("lock", "sm"), count,
                        button("Clear all", { onclick: () => {
                            common.forEach((m) => { boxes[m].value = ""; boxes[m].classList.remove("is-changed"); });
                            paintCount();
                        } }),
                        done),
                ];
            }, { width: 600 });
        }

        // Marker names across the tables (server/panel.py). Names written
        // differently ("cd3", "Ki-67") are matched by themselves and listed
        // here, each one can be kept apart; the same marker under another
        // name ("PTPRC" / "CD45") is only suggested, and matched when the
        // scientist says so; a marker in some tables only is left out of the
        // join, and said. Null when the tables agree.
        acrossRow() {
            const M = this.data.markers || {};
            const tables = this.data.rows.filter((r) => r.has_table);
            const open = (M.suggest || []).filter((x) => !x.accepted);
            const left = M.left_out || [];
            if (tables.length < 2 || !((M.matched || []).length || (M.suggest || []).length || left.length)) return null;
            const kept = (M.common || []).length;
            const total = M.union || kept + left.length;
            const heavy = kept < total / 2;
            const desc = n(kept) + " of " + n(total) + " in every table" + (open.length ? " · " + n(open.length) + " to confirm" : "");
            return Kit.row({ icon: "layers", title: "Markers across tables", desc,
                className: open.length || heavy ? "is-notice" : "",
                control: button("Review", { class: "sm-btn-sm", onclick: () => this.acrossDialog() }) });
        }

        // The tables' marker names: possible synonyms to confirm (only the scientist can), names matched by
        // their spelling (each can be kept apart) and names in some tables only. Built for thousands of names:
        // each list scrolls inside a fixed height and filters in place, so nothing moves as it is used.
        acrossDialog() {
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = cell.params || {};
            const M = this.data.markers || {};
            const keep = new Set(params.keep_apart || []);
            const match = Object.assign({}, params.match || {});
            const before = JSON.stringify([Object.keys(match).sort(), [...keep].sort()]);
            let apply = null;
            const changed = () => {
                if (apply) apply.disabled = JSON.stringify([Object.keys(match).sort(), [...keep].sort()]) === before;
            };
            const where = (w) => !w ? "" : w.count <= 3 ? w.some.join(", ") : n(w.count) + " of " + n(w.of) + " tables";
            const nameChip = (name, w) => h("span.sm-across-name", { title: name + (w ? " · " + where(w) : "") },
                h("code", null, name.trim() !== name ? "“" + name + "”" : name), w ? h("span.sm-across-where", null, where(w)) : null);
            const pair = (from, to, tables) => h("div.sm-across-pair", null, ...from.map((x) => nameChip(x, tables && tables[x])),
                h("span.sm-setup-arrow", null, icon("arrowR", "xs")), nameChip(to, tables && tables[to]));
            const rowOf = (text, body, box) => {
                const row = h(box ? "label.sm-across-row" : "div.sm-across-row.is-plain", null, body, box ? box.node : null);
                row.dataset.find = text.toLowerCase();
                return row;
            };

            const boxes = [];
            const confirm = (M.suggest || []).map((x) => {
                const box = Kit.checkbox({ checked: Boolean(x.accepted), label: "Match " + x.names.join(", ") + " with " + x.to,
                    onChange: (on) => { x.names.forEach((nm) => { if (on) match[nm] = x.to; else delete match[nm]; }); changed(); } });
                boxes.push({ box, x });
                const why = /graph/.test(x.why) ? "Marker graph" : "Measurement suffix";
                return rowOf([x.to].concat(x.names).join(" "), h("div.sm-across-pair", null, pair(x.names, x.to, x.tables),
                    h("span.sm-across-why", { title: x.why }, why)), box);
            });
            const spelled = (M.matched || []).map((m) => {
                const names = [m.to].concat(m.names);
                const box = Kit.checkbox({ checked: !names.some((x) => keep.has(x)), label: "Match " + m.names.join(", ") + " with " + m.to,
                    onChange: (on) => { names.forEach((x) => keep.delete(x)); if (!on) names.forEach((x) => keep.add(x)); changed(); } });
                return rowOf(names.join(" "), pair(m.names, m.to), box);
            });
            const offered = new Set((M.suggest || []).flatMap((x) => [x.to].concat(x.names)));
            const only = (M.left_out || []).filter((nm) => !offered.has(nm))
                .map((nm) => rowOf(nm, nameChip(nm, (M.only_in || {})[nm])));

            // One section: its title and count, its action on the right, one line, then its list.
            const section = (title, hint, rows, action) => {
                if (!rows.length) return null;
                const long = rows.length > 12;
                // A long list keeps one height while it is filtered, so the dialog never jumps.
                const list = h("div.sm-across-list" + (long ? ".is-long" : ""), null, ...rows);
                let filter = null;
                if (long) {
                    const empty = h("div.sm-across-empty", { hidden: true }, "No name matches.");
                    list.append(empty);
                    filter = Kit.input({ icon: "search", placeholder: "Search", label: "Search " + title.toLowerCase(), clearable: true });
                    filter.input.type = "search";
                    filter.input.addEventListener("input", () => {
                        const q = filter.input.value.trim().toLowerCase();
                        let shown = 0;
                        rows.forEach((r) => { const on = !q || r.dataset.find.includes(q); r.hidden = !on; shown += on ? 1 : 0; });
                        empty.hidden = shown > 0;
                    });
                }
                return h("section.sm-across-sec", null,
                    h("div.sm-across-head", null, h("h2.sm-across-title", null, title, Kit.badge(rows.length)), h("span.sm-spacer"), action || null),
                    hint ? h("p.sm-across-hint", null, hint) : null,
                    filter ? h("div.sm-across-filter", null, filter.node) : null,
                    list);
            };

            this.ws.dialog((close) => {
                apply = button("Apply", { kind: "primary", onclick: async () => {
                    apply.disabled = true;
                    apply.classList.add("is-busy");
                    ctx.setParams(cell.id, { match: Object.keys(match).length ? match : null, keep_apart: keep.size ? [...keep] : null }, true);
                    try {
                        await this.ws.flush();
                        this.plan = null;
                        await this.load();
                    } catch (err) { /* the step repaints with what it has */ }
                    close();
                    if (this.main) { this.paintStage(); this.paintRail(); this.paintFoot(); }
                } });
                apply.disabled = true;
                const all = confirm.length > 1 ? button("Match all", { class: "sm-btn-sm", onclick: () => {
                    boxes.forEach(({ box, x }) => { box.set(true); x.names.forEach((nm) => { match[nm] = x.to; }); });
                    changed();
                } }) : null;
                return [
                    h("div.sm-dialog-head", null,
                        h("div", null, h("h1", null, "Markers across tables"),
                            h("p", null, "Tables are joined on the markers they all have. Your files are not changed.")),
                        window.ScimapDom.iconButton("x", "Close", close)),
                    h("div.sm-dialog-body.sm-across", null,
                        section("To confirm", "The same stain under two names? Only you can say.", confirm, all),
                        section("Matched by spelling", "Untick to keep apart.", spelled),
                        section("Left out", "Not in every table.", only)),
                    h("div.sm-dialog-foot", null, h("span.sm-spacer"), button("Cancel", { onclick: close }), apply),
                ];
            }, { width: 640 });
        }

        // DNA, autofluorescence and background channels: no cell type is
        // read from them, so they are left out unless switched off. They
        // stay in the table; the server's rule names them.
        nuclearRow() {
            const cell = this.prepare;
            const ctx = this.ctx();
            const params = cell.params || {};
            const strip = String(params.strip || "");
            const c = this.markerCounts();
            const found = c.common.filter((m) => c.named.has(m));
            const state = h("span.sm-setup-switch-text");
            const chips = h("div.sm-setup-chips");
            const count = h("span");
            const paint = () => {
                const now = this.markerCounts();
                state.textContent = now.dropped ? "Left out" : "Kept";
                chips.classList.toggle("is-dropped", now.dropped);
                count.textContent = now.dropped ? n(now.kept) + " of " + plural(now.chosen.length, "marker") + " analyzed"
                    : "All " + plural(now.chosen.length, "marker") + " analyzed";
            };
            found.forEach((m) => chips.append(h("span.sm-setup-chip", { title: m },
                icon("nucleus", "xs"), h("span.sm-setup-chip-name", null, stripped(m, strip)))));
            if (!found.length) {
                const off = window.ScimapUi.toggle({ on: false, label: "Leave out DNA, autofluorescence and background" });
                off.node.disabled = true;
                if (this.counts()) return null;  // Counted genes have no such channels.
                return Kit.row({ icon: "nucleus", title: "DNA, autofluorescence and background",
                    desc: "SCIMAP Pro's list of nuclear, blank, autofluorescence and background channels found none here.",
                    control: h("span.sm-setup-switch.is-off", null, off.node, h("span.sm-setup-switch-text", null, "None")) });
            }
            const sw = window.ScimapUi.toggle({ on: c.dropped, label: "Leave out DNA, autofluorescence and background",
                onChange: (on) => {
                    ctx.setParams(cell.id, { drop_dna: on }, true);
                    this.plan = null;
                    this.refreshCounts();
                } });
            paint();
            this.countNodes.push(paint);
            return Kit.row({ icon: "nucleus", title: "DNA, autofluorescence and background",
                desc: "Channels that mark no cell type (nuclear, blank, secondary, autofluorescence, background). " +
                    ((this.data.markers || {}).drop_default !== false ? "Left out by default; kept in your table."
                        : "Kept unless you leave them out; their values then stay in the cell metadata."),
                control: h("label.sm-setup-switch", null, sw.node, state),
                below: h("div.sm-setup-below.is-row", null, chips, h("span.sm-setup-count", null, count)) });
        }

        /** Tables to be joined whose values are on different scales, AnnData among them (`working.mixed_scales`). */
        mixedScales() {
            const kinds = new Set(this.tabular().concat(this.anndata()).map((r) => r.values)
                .filter((v) => v && v !== "unclear").map((v) => v === "raw" ? "raw" : "logged"));
            return kinds.size > 1;
        }

        logRow() {
            const cell = this.prepare;
            const ctx = this.ctx();
            const choice = this.logChoice();
            const values = new Set(this.tabular().concat(this.anndata()).map((r) => r.values).filter((v) => v && v !== "unclear"));
            const why = this.mixedScales() ? (choice.on ? "Some tables are logged already: only the raw ones are logged."
                : "Some tables are logged already and some raw. Turn on to log the raw ones.")
                : values.has("logged") ? "These values look logged already, so log1p is off."
                    : values.has("scaled") ? "These values include negative numbers, so they were transformed already; log1p is off."
                        : values.has("raw") ? "These look like raw intensities, so log1p is on."
                            : "The values do not say; log1p is on, as SCIMAP Pro's reader does by default.";
            const sw = window.ScimapUi.toggle({ on: choice.on, label: "Log-transform the intensities",
                onChange: (on) => {
                    ctx.setParams(cell.id, { log: on }, true);
                    setTimeout(() => { this.plan = null; this.paintStage(); this.paintRail(); }, 0);
                } });
            const layer = (name, text, main) => h("div.sm-setup-layer" + (main ? ".is-main" : ""), null,
                h("code", null, name), h("span", null, text), main ? Kit.pill("ok", "Analyzed") : null);
            const layers = choice.on
                ? h("div.sm-setup-layers", null, layer("raw", "Original intensities, kept unchanged"), layer("log", "log1p values, saved as their own layer", true))
                : h("div.sm-setup-layers.is-one", null, layer("X", "The values as they are in the table", true));
            const desc = choice.chosen ? (choice.on ? "On, chosen by you. " : "Off, chosen by you. ") + why.replace(/, so log1p is (on|off)\.|; log1p is (on|off)\./, ".") : why;
            return Kit.row({ icon: "sliders", title: "Log-transform (log1p)", desc,
                control: h("label.sm-setup-switch", null, sw.node, h("span.sm-setup-switch-text", null, choice.on ? "On" : "Off")),
                below: h("div.sm-setup-below", null, layers,
                    h("p.sm-setup-small", null, icon("lock", "xs"), "Your table file is not modified.",
                        choice.chosen ? h("button.sm-btn-link", { type: "button", onclick: () => {
                            ctx.setParams(cell.id, { log: null }, true);
                            setTimeout(() => { this.plan = null; this.paintStage(); }, 0);
                        } }, "Decide from the values") : null)) });
        }

        folderFold() {
            const cell = this.prepare;
            const d = this.data;
            // In plain sight, not under Advanced: where the results go is a
            // choice people make, not a setting they hunt for.
            // A settings row (scimapPrepare.js folderBlock), first on the step, as Markers and Marker names below it.
            return h("div.sm-setup-settings", null, window.ScimapPrepare.folderBlock(cell, this.ctx(), d));
        }

        // -- 4. Tissue pieces (only when Prepare found some) ----------------------------
        //
        // The same panel the data card used (scimapPieces.js): the decision on top, each image's pieces on a
        // map below. Its answers are auto-saved as they are chosen; right after Prepare the footer applies
        // them and opens the notebook, later the panel's own Apply does.

        stepPieces(node) {
            this.earlyBar = null;
            if (this.earlyBusy()) {
                this.head(node, "Tissue pieces", "Looking for images that hold more than one piece of tissue, from where the cells sit.");
                node.append(this.earlyProgress());
                return;
            }
            const P = this.pieceInfo();
            const k = P ? P.multi.length : 0;
            const failed = this.early && ["failed", "skipped"].includes(this.early.status) && !(this.ws.view.working || {}).exists;
            this.head(node, "Tissue pieces", k
                ? "Define how tissue pieces are grouped for sample comparisons and spatial analysis. By default, all pieces "
                    + "in an image are treated as one sample. Change this if they come from different patients or specimens, "
                    + "or if you prefer to analyze them as separate samples."
                : failed ? "Not looked for yet. Prepare data looks for them when it makes the data, and asks here if it finds any."
                    : "No image holds more than one piece of tissue.");
            const why = failed && (this.early.reason || this.early.error);
            if (why) node.append(h("p.sm-setup-small", null, icon("info", "xs"), why));
            if (!P || !window.ScimapPieces) return;
            const cell = this.prepare;
            const ctx = Object.assign({}, this.ctx(), {
                view: this.ws.view, work: this.ws.view.working || {},
                // Before Prepare the panel's answers come back as the step's new state.
                setPieces: (p) => { if (this.early) this.early = Object.assign({}, this.early, { pieces: p }); },
                rerender: () => { if (this.main && this.state.step === "pieces") { this.paintStage(); this.paintFoot(); this.paintRail(); } },
            });
            node.append(Kit.card({ className: "is-pieces" }, window.ScimapPieces.panel(ctx, cell, P)));
        }

        /** The look's progress: images done of all, filled as each one is (the notebook's own bar). */
        earlyProgress() {
            const what = h("span.sm-progress-what");
            const count = h("span.sm-progress-time");
            const fill = h("span.sm-bar-fill");
            const bar = h("span.sm-bar.sm-progress-bar", { role: "progressbar", "aria-label": "Looking for tissue pieces",
                "aria-valuemin": "0", "aria-valuemax": "100" }, fill);
            const paint = (e) => {
                const total = Number(e.total) || 0;
                const done = Number(e.done) || 0;
                const f = total ? Math.max(0, Math.min(1, done / total)) : null;
                bar.classList.toggle("is-determinate", f !== null);
                fill.style.transform = "scaleX(" + (f || 0) + ")";
                if (f !== null) bar.setAttribute("aria-valuenow", String(Math.round(f * 100)));
                what.textContent = e.status === "queued" ? (e.stage || "Waiting for the step that is running")
                    : e.stage || "Reading the cell positions";
                count.textContent = total ? done + " of " + plural(total, "image") : "";
            };
            paint(this.early || {});
            this.earlyBar = paint;
            return Kit.card({ className: "is-pieces-progress" }, h("div.sm-kit-card-body", null,
                h("div.sm-progress", null, h("div.sm-progress-line", null, what, count), bar),
                h("p.sm-setup-small", null, icon("info", "xs"),
                    "This runs in the background and reads only the positions. You can go back and change anything meanwhile.")));
        }

        // -- 5. Review ----------------------------------------------------------------

        stepReview(node) {
            const d = this.data;
            this.head(node, "Review and prepare", "Check the summary, then make the working file SCIMAP Pro analyzes.");
            const cell = this.prepare;
            if (cell && cell.state === "failed") node.append(window.ScimapCells.failure(cell, this.ctx()));
            else if (cell && this.state.refused) {
                const err = this.state.refused;
                node.append(window.ScimapCells.failure(Object.assign({}, cell, { state: "failed",
                    run: Object.assign({}, cell.run || {}, { status: "failed",
                        error: { code: err.code, message: err.message, detail: err.detail, action: err.action } }) }), this.ctx()));
            }
            const rows = d.rows || [];
            const tables = rows.filter((r) => r.has_table);
            const params = (cell && cell.params) || {};
            // An edit opens the section in this frame and comes back here; the
            // rows it changed are marked until the data is prepared.
            const marked = this.state.marked || new Set();
            const edit = (step, opts) => h("button.sm-btn.sm-btn-sm.sm-btn-quiet.sm-setup-edit", { type: "button",
                "aria-label": "Edit", onclick: () => this.edit(step, opts) }, icon("pen", "xs"), h("span", null, "Edit"));
            const summary = h("div.sm-setup-sum");
            const line = (iconName, label, value, action, key) => summary.append(h("div.sm-setup-sum-row" + (key && marked.has(key) ? ".is-marked" : ""), null,
                h("span.sm-setup-sum-icon", null, icon(iconName, "sm")),
                h("span.sm-setup-sum-k", null, label, key && marked.has(key) ? h("span.sm-setup-changed", null, "Changed") : null),
                h("div.sm-setup-sum-v", null, value),
                action || h("span")));

            // Data
            const projectText = rows.length === 1
                ? h("span", null, h("strong", null, rows[0].project), h("span.sm-muted", null, " · " + (rows[0].kind || "no table")))
                : h("span", null, h("strong", null, plural(rows.length, "project")),
                    h("span.sm-muted", null, (rows.length <= 3 ? " · " + some(rows.map((r) => r.project), 3) : "")
                        + (d.context.kind === "dataset" ? " · dataset " + d.context.name : "")));
            line("fileTable", rows.length === 1 ? "Project" : "Projects", projectText, edit("data"), "projects");
            line("cluster", "Cells", h("strong.sm-setup-num", null, n(d.cells || 0)), null);
            const c = this.markerCounts();
            if (tables.length) {
                const ad = ANNDATA.includes(tables[0].type);
                // Markers are chosen under Preprocess for every table but counts (which keep every feature).
                const picks = !this.counts() && c.common.length > 0;
                const M = d.markers || {};
                const open = (M.suggest || []).filter((x) => !x.accepted).length;
                const out = (M.left_out || []).length;
                line("grid", ad ? "Features" : "Markers", h("span", null, h("strong.sm-setup-num", null, n(picks ? c.kept : c.common.length)),
                    picks && c.kept < c.common.length ? h("span.sm-muted", null, " of " + n(c.common.length)) : null,
                    out ? h("span" + (open ? ".sm-setup-warn-text" : ".sm-muted"), null, " · " + n(out) + " not in every table, left out"
                        + (open ? " (" + open + " could be matched)" : "")) : null),
                    edit(picks || out ? "preprocess" : "columns"), "markers");
                // An answer not saved yet (a required role missing) is what the page shows.
                const group = this.groups()[0];
                const draft = group && this.state.drafts[group.key];
                const first = draft ? Object.assign({}, tables[0], { roles: draft.roles, metadata: draft.metadata }) : tables[0];
                // A cell-type column is metadata here as on Columns: counted with it, not mapped.
                const roles = MAPPED;
                const metaCount = TABULAR.includes(first.type)
                    ? Math.max(0, (first.metadata || []).length - roles.filter((r) => first.roles && first.roles[r]).length)
                    : (first.metadata || []).length;
                line("tag", "Metadata", h("span", null, h("strong.sm-setup-num", null, n(metaCount)), h("span.sm-muted", null, metaCount === 1 ? " column" : " columns")), edit("columns"), "metadata");
                if (first.type !== "xenium") {
                    const map = h("div.sm-setup-map");
                    // What Columns asks, and no more: an AnnData keeps its own cell names (no Cell ID to choose),
                    // and a file split into one project per image has no Image ID to choose either.
                    const shown = ANNDATA.includes(first.type)
                        ? ["x", "y"].concat((first.subset || {}).column ? [] : ["image_id"]) : roles;
                    // An AnnData's positions left empty are read from the file (its obsm), as Columns says.
                    const ownXY = ANNDATA.includes(first.type);
                    shown.forEach((r) => {
                        const v = first.roles && first.roles[r];
                        const xy = r === "x" || r === "y";
                        map.append(h("span.sm-setup-map-pair", null, h("span.sm-setup-map-k", null, ROLE_WORDS[r]),
                            v ? h("code.sm-setup-map-v", { title: v }, v)
                                : h("span.sm-setup-map-v.is-none" + (xy && !ownXY ? ".is-missing" : ""), null,
                                    r === "image_id" ? "One image" : r === "cell_id" ? "Numbered 1…n"
                                        : xy ? (!ownXY ? "Not chosen" : first.no_positions ? "None" : "From the file") : "None")));
                    });
                    line("table", "Column mapping", map, edit("columns"), "mapping");
                    // Every distance and radius rests on it: said before the run, the one that is missing above all.
                    if (!first.no_positions && !this.counts()) {
                        const sizes = Array.from(new Set(rows.filter((r) => r.has_table).map((r) => r.pixel_size || null)));
                        const known = sizes.filter(Boolean).map(Number).sort((a, b) => a - b);
                        const text = !known.length ? "Not set · distances in the table's own units"
                            : (known.length === 1 ? String(known[0]) : known[0] + " to " + known[known.length - 1]) + " µm"
                                + (sizes.includes(null) ? " · not set for some images" : "");
                        line("distance", "Pixel size", known.length ? h("strong.sm-setup-num", null, text) : h("span.sm-muted", null, text),
                            tables.some((r) => !(r.image && r.pixel_size)) ? edit("columns") : null, "pixel");
                    }
                }
            }
            const sheet = d.samples || {};
            const cols = sheet.columns || [];
            const m = d.match || {};
            line("list", "Sample details", cols.length
                ? h("span", null, h("strong", null, plural(cols.length, "column")), h("span.sm-muted", null, " · " + cols.join(", ") + (m.images ? " · " + m.matched + " of " + plural(m.images, "image") + " matched" : "")))
                : h("span.sm-muted", null, "None · optional"),
            cols.length ? edit("data", { samples: true }) : h("button.sm-btn.sm-btn-sm.sm-btn-quiet.sm-setup-edit", { type: "button", onclick: () => this.edit("data", { samples: true }) }, icon("plus", "xs"), h("span", null, "Add")),
            "samples");
            const P = this.pieceInfo();
            if (P) {
                const words = { separate: "separate samples", same: "pieces of one sample", one: "not separate" };
                const said = Array.from(new Set(Object.values(P.answers || {}))).map((a) => words[a]).filter(Boolean);
                const left = (P.missing || []).length;
                line("layers", "Tissue pieces", h("span", null, h("strong", null, plural(P.multi.length, "image") + " of several pieces"),
                    h("span.sm-muted", null, " · " + (left ? plural(left, "image") + " to answer" : said.join(", ") + (P.answers_pending ? " · not applied yet" : "")))),
                edit("pieces"), "pieces");
            }
            const tags = h("div.sm-setup-tags");
            if (this.counts()) tags.append(h("span.sm-setup-tag", null, "Counts kept as they are"));
            else if (this.tabular().length) {
                const choice = this.logChoice();
                tags.append(h("span.sm-setup-tag", null, choice.on ? "log1p" : "No log transform"));
                if (c.chosen.length < c.common.length) tags.append(h("span.sm-setup-tag", null, c.chosen.length + " of " + c.common.length + " markers"));
                if (params.strip) tags.append(h("span.sm-setup-tag", null, "“" + params.strip + "” removed from names"));
                if (c.dropped && c.channels.length) tags.append(h("span.sm-setup-tag", null, "DNA, AF and background left out"));
            } else {
                tags.append(h("span.sm-setup-tag", null, "Read as it is"));
                if (c.chosen.length < c.common.length) tags.append(h("span.sm-setup-tag", null, c.chosen.length + " of " + c.common.length + " markers"));
                if (c.dropped && c.channels.length) tags.append(h("span.sm-setup-tag", null, "DNA, AF and background left out"));
            }
            const renamed = this.renamed(c.common);
            if (renamed.length) tags.append(h("span.sm-setup-tag", null, plural(renamed.length, "marker") + " renamed"));
            if (this.state.sample && d.cap) tags.append(h("span.sm-setup-tag", null, "Sample of " + n(d.cap) + " cells"));
            line("sliders", "Preprocessing", tags, edit("preprocess"), "preprocessing");

            // The right column: the checks (what stops Prepare, what to look
            // at), then what it makes. Before the data is prepared only what
            // the setup can see is checked; afterwards the prepared data's own
            // report joins it, with its fixes in place.
            const w = this.ws.view.working || {};
            const status = window.ScimapChecks.panel(this.ws, this.checks(), {
                prepared: this.prepared(), before: !this.prepared(),
                ready: { title: this.prepared() ? "Ready to prepare again" : "Ready to prepare",
                    text: this.prepared() ? "The data's checks passed. Preparing again keeps your steps." : "Every required answer is in place." },
                blockedText: "Prepare data is available once these are fixed.",
                onSetup: (step, group) => this.edit(step, { group: this.groupIndex(group) }),
                onChanged: () => { if (this.main && this.state.step === "review") { this.paintStage(); this.paintFoot(); } },
            });
            const choice = this.logChoice();
            const layerName = this.counts() || !this.tabular().length ? "X" : choice.on ? "log" : "X";
            const outNode = h("div.sm-setup-out-path");
            // The notebook's own file (BEGINNER-R5-14), and whether it is the
            // person's own .h5ad, which results are written into (D13).
            const fileFact = h("li.sm-setup-own-fact");
            const paintOut = (plan) => {
                outNode.innerHTML = "";
                if (plan && plan.path) outNode.append(Kit.path(plan.path));
                else outNode.append(h("span.sm-kit-path", null, h("span.sm-kit-path-name.sm-muted", null, "Working out the name…"),
                    Kit.path(d.results_dir || d.default_results_dir, { folder: true })));
                fileFact.hidden = !(plan && plan.mode === "in_place");
                fileFact.replaceChildren(...(plan && plan.mode === "in_place"
                    ? [icon("pen", "xs"), h("span", null, "Results are written into this file")]
                    : [icon("lock", "xs"), h("span", null, "Your original files are not changed")]));
            };
            paintOut(this.plan);
            const facts = h("ul.sm-setup-facts", null,
                h("li", null, icon("database", "xs"), h("span", null, "The analysis reads ", h("code", null, layerName),
                    layerName === "log" ? h("span", null, "; the originals stay in ", h("code", null, "raw")) : null)),
                // Where it runs and whether files change: the footer beside Prepare data says it.
                fileFact);
            const output = Kit.card({ title: "Output", icon: null, className: marked.has("output") ? "is-marked" : null,
                actions: [marked.has("output") ? h("span.sm-setup-changed", null, "Changed") : null,
                    h("button.sm-btn.sm-btn-sm.sm-btn-quiet.sm-setup-edit", { type: "button",
                        "aria-label": "Change the results folder", onclick: () => this.edit("preprocess", { advanced: true }) }, icon("pen", "xs"), h("span", null, "Edit"))].filter(Boolean) },
            h("div.sm-kit-card-body", null, h("div.sm-setup-out", null, h("span.sm-setup-out-icon", null, icon("file", "sm")), outNode), facts));
            node.append(h("div.sm-setup-review", null,
                Kit.card({ title: "Summary", className: "is-summary" }, summary),
                h("div.sm-setup-side", null, status, output)));
            node.append(this.imagesCard());
            if (!this.plan) {
                const folder = d.results_dir || d.default_results_dir;
                API.plan(this.nb.id, folder).then((a) => {
                    this.plan = a.plan;
                    if (this.state.step === "review" && !this.running && this.main) {
                        paintOut(this.plan);
                        if ((this.plan.problems || []).length) { this.paintStage(); this.paintFoot(); }
                        // The footer says whether files change, which only the plan knows (an AnnData used in place).
                        else if (this.plan.mode === "in_place") this.paintFoot();
                    }
                }).catch(() => null);
            }
        }

        /** Project / image file / table image value / display name / status.
         *  Before Prepare the values are what Prepare will write; afterwards
         *  they are the image registry's (server/images.py), editable in
         *  Edit data settings. */
        imagesCard() {
            const C = window.ScimapChecks;
            const files = window.ScimapChecks.imageFiles(this.data.rows);
            const body = h("div.sm-kit-card-body.sm-setup-images");
            let desc;
            if (this.prepared()) {
                desc = "How each image value of the prepared table matches a project. The table's values are never renamed.";
                const key = String(this.ws.view.notebook.revision || "") + ":" + JSON.stringify(this.ws.view.notebook.image_links || {});
                if (!this.mapCache || this.mapCache.key !== key) this.mapCache = { key, promise: C.api.settings(this.ws) };
                body.append(h("div.sm-setup-loading.is-inline", null, h("span.sm-spin"), "Reading the image matching…"));
                this.mapCache.promise.then((a) => {
                    const images = (a.settings || {}).images || {};
                    body.innerHTML = "";
                    body.append(C.mapping(this.ws, C.rowsFromMap(images, files), { column: images.column }));
                }).catch((err) => {
                    this.mapCache = null;
                    body.innerHTML = "";
                    body.append(h("p.sm-setup-small", null, icon("warning", "xs"), "The image matching could not be read: " + err.message));
                });
            } else {
                desc = "Each project's cells carry its image's name, so results land on the right image.";
                const rows = (this.data.rows || []).filter((r) => r.has_table).map((r) => {
                    const sub = r.subset || {};
                    const inPlace = ANNDATA.includes(r.type) && r.type !== "xenium" && !sub.value;
                    return { project: r.project, file: files[r.project], value: inPlace ? null : (sub.value || r.project),
                        display: r.project, status: inPlace ? "later" : "planned" };
                });
                body.append(C.mapping(this.ws, rows, {}));
            }
            return Kit.card({ title: "Images", desc, className: "is-images",
                actions: this.prepared() ? [h("button.sm-btn.sm-btn-sm", { type: "button", onclick: () => window.ScimapSettings.open(this.ws, { focus: "images" }) },
                    icon("sliders", "xs"), h("span", null, "Edit matching"))] : null }, body);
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
            this.head(node, "Preparing the data", "This runs on this computer. " +
                (this.plan && this.plan.mode === "in_place" ? "Results are written into your file." : "Your files are not changed."));
            const stages = [];
            rows.forEach((r) => {
                if (r.type === "parquet") stages.push("Converting " + r.file + " to CSV for the reader");
                stages.push("Reading " + r.file);
            });
            if (rows.length > 1) stages.push("Joining the projects");
            else stages.push("Writing the working file");
            if (((d.samples || {}).columns || []).length) stages.push("Adding the sample metadata");
            // The tissue pieces: looked for in every Prepare; split, and a viewer project made for each piece,
            // when the Tissue pieces step said separate samples.
            stages.push("Looking for separate pieces of tissue");
            if (this.runPieces === "split") stages.push("Writing the tissue pieces");
            stages.push("Asking SCIMAP Pro how to read it");
            if (this.runPieces === "split") stages.push("Making a viewer project for each piece");
            const said = this.finishing ? "Making a viewer project for each piece" : String(job.stage || "");
            let at = stages.findIndex((s) => said && (said === s || said.indexOf(s) === 0 || s.indexOf(said) === 0));
            if (at < 0 && this.finishing) at = stages.length - 1;
            // A stage this list does not name keeps the furthest one reached: never back to the first file.
            if (cell.state !== "queued" || this.finishing) at = Math.max(at, this.runAt == null ? 0 : this.runAt, 0);
            else if (at < 0) at = -1;
            this.runAt = at;
            const list = h("ol.sm-setup-run");
            stages.forEach((s, i) => list.append(h("li.sm-setup-run-item" + (i < at ? ".is-done" : i === at ? ".is-current" : ""), null,
                h("span.sm-setup-run-mark", null, i < at ? icon("check", "xs") : i === at ? h("span.sm-spin") : null),
                h("span", null, s))));
            // The run's own clock, kept through the last stage (made after the run, when it has no job).
            const started = job.started_at ? job.started_at * 1000 : (this.runStarted || Date.now());
            this.runStarted = started;
            const clock = h("span.sm-muted");
            const tick = () => { clock.textContent = window.ScimapDom.clock((Date.now() - started) / 1000) + " elapsed"; };
            tick();
            this.ws.ctx().ticker("setup", () => { if (clock.isConnected) tick(); });
            node.append(Kit.card({ title: cell.state === "queued" && !this.finishing ? "Waiting for the step that is running" : "Working",
                actions: this.finishing ? [clock] : [clock, button("Cancel", { icon: "stop", class: "sm-btn-sm", onclick: () => this.ws.cancel(cell.id) })] },
            h("div.sm-kit-card-body", null, list)));
        }
    }

    /** The drop area for cell tables. Desktop drops arrive as paths
     *  (browsePicker.js); a browser hands over the file's bytes, which core
     *  stages for a CSV or Parquet (`/upload_data_file`); an .h5ad is read
     *  where it is, so it is chosen with Browse. `compact` is the one-line
     *  form shown once there are projects; `extras` are the other ways in.
     *  Returns {node, off}. */
    function dropArea(ws, onPaths, onBrowse, compact, extras) {
        const browse = h("button.sm-btn.sm-btn-primary.sm-setup-browse", { type: "button", onclick: onBrowse },
            icon("folder", "sm"), h("span", null, "Browse file…"));
        const status = h("span.sm-setup-drop-status", { role: "status", "aria-live": "polite" });
        // A browser drop only carries a file's bytes (no path, no .h5ad, no
        // folder), so dropping is offered in words only in the desktop app.
        const desktopDrop = Boolean(window.PlexoraDesktop) && typeof attachDropTarget === "function";
        let zone;
        if (compact) {
            zone = h("div.sm-setup-drop.is-compact", { "data-guide": "setup.drop" },
                h("span.sm-setup-drop-icon", null, icon("upload", "sm")),
                h("div.sm-setup-drop-body", null,
                    h("strong", null, "Add another table"),
                    h("span.sm-setup-drop-sub", null, desktopDrop
                        ? "Drag and drop a CSV, TSV, Parquet, .h5ad or SpatialData (.zarr) here, or browse"
                        : "A CSV, TSV, Parquet, .h5ad or SpatialData (.zarr) file"),
                    status),
                h("div.sm-setup-drop-actions", null,
                    h("button.sm-btn.sm-btn-sm", { type: "button", onclick: onBrowse }, icon("folder", "xs"), h("span", null, "Browse…")),
                    extras ? extras.map((b) => { b.classList.add("sm-btn-sm"); return b; }) : null));
        } else {
            zone = h("div.sm-setup-drop" + (extras ? "" : ".is-bare"), { "data-guide": "setup.drop" },
                h("div.sm-setup-drop-main", null,
                    h("span.sm-setup-drop-icon", null, icon("fileTable")),
                    h("strong.sm-setup-drop-title", null, "Add your cell table"),
                    h("span.sm-setup-drop-sub", null, "CSV, TSV, Parquet, .h5ad or SpatialData (.zarr)"),
                    browse,
                    desktopDrop ? h("span.sm-setup-drop-or", null, "or drag and drop it here") : null,
                    status),
                extras ? h("div.sm-setup-drop-more", null, extras) : null);
        }
        const busy = (name) => {
            zone.classList.toggle("is-busy", Boolean(name));
            status.innerHTML = "";
            if (name) status.append(h("span.sm-spin"), "Adding " + name + "…");
        };
        const take = (paths) => onPaths(paths, busy);
        if (window.PlexoraDesktop && typeof attachDropTarget === "function") {
            // eslint-disable-next-line no-undef
            const off = attachDropTarget(zone, {
                count: "many",
                accepts: (path, name) => (TABLE_NAME.test(name) || /\.zarr\/?$/i.test(name) ? true
                    : "Prepare takes cell tables. Use Import from Plexora for images, masks and runs."),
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
                if (/\.(h5ad|zarr)$/i.test(file.name)) { ws.toast(file.name + " is read where it is: choose it with Browse."); continue; }
                if (!UPLOADABLE.test(file.name)) { ws.toast(file.name + " is not a cell table. Use Import from Plexora for images and runs."); continue; }
                if (file.size > UPLOAD_LIMIT) { ws.toast(file.name + " is larger than 512 MB: choose it with Browse instead."); continue; }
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
        // A SpatialData store is a .zarr folder: chosen as a dataset beside the table files.
        const chosen = await picker.pick({ title: "Choose a cell table",
            accept: { files: [".csv", ".tsv", ".txt", ".parquet", ".pq", ".h5ad"], datasets: ["zarr", "spatialdata"] } });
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

    return { Setup, STEPS, dropArea, pickTable, remember, sheetKey };
})();
