// The SCIMAP page: header, banners, tool sidebar, the column of steps, and
// the page-wide states (no project, no licence, not installed, website).
//
// The server is the source of truth for the notebook; this file renders its
// view, sends edits as operations (settings debounced, structure at once),
// and polls while a step is queued or running. A step is re-rendered only
// when its own server view changes, so a poll never takes focus from a field.
window.ScimapWorkspace = (function () {
    "use strict";
    const { h, icon, button, iconButton, n, bytes, tildePath } = window.ScimapDom;
    const API = window.ScimapApi;
    const Cells = () => window.ScimapCells;
    const SIDEBAR_KEY = "plexora.scimap.sidebar";
    const INSPECTOR_KEY = "plexora.scimap.inspector";
    const RETURN_KEY = "plexora:scimap-return";
    // Gating in the viewer (scimapViewerReturn.js): the card there names this notebook and offers Done.
    const GATING_KEY = "plexora:scimap-gating";
    // Left by the viewer's gating Done for a Cell types step: recompute it here (afterRegate).
    const REGATE_KEY = "plexora:scimap-regate";
    //: The data tools in the top bar's middle: not in the tool list as well.
    const HELPER_TOOLS = new Set(["regions", "subset"]);
    //: A row of the tool list: not a top-bar tool, and not Gate in the viewer,
    //: which the Gate step's View in tissue opens (Gating is one row).
    // A retired tool (Cell types by ROI, Expression between ROIs: folded into Cell composition and Marker
    // expression) still opens and reruns in a notebook that holds it; the list no longer offers it.
    const listedTool = (t) => !HELPER_TOOLS.has(t.id) && !t.viewer && !t.retired;

    function store(key, value) {
        try {
            if (value === undefined) return window.localStorage.getItem(key);
            if (value === null) window.localStorage.removeItem(key);
            else window.localStorage.setItem(key, value);
        } catch (err) { /* private mode: a preference, not state */ }
        return null;
    }

    // The last view this tab drew of each notebook, for its next visit (Back to
    // analysis, a reload): drawn at once while the server answers. This tab's
    // only (sessionStorage), the three most recent notebooks, and none that is
    // too large to be worth it. A store that refuses is no store.
    const ViewCache = {
        PREFIX: "plexora.scimap.view.",
        INDEX: "plexora.scimap.views",
        KEEP: 3,
        LIMIT: 1500000,
        read(id) {
            try {
                const kept = JSON.parse(window.sessionStorage.getItem(this.PREFIX + id) || "null");
                return kept && kept.view && kept.view.notebook && kept.view.notebook.id === id ? kept.view : null;
            } catch (err) { return null; }
        },
        write(id, view) {
            if (!id || !view || !view.notebook) return;
            try {
                // The guide's catalogue is asked for afresh on every visit.
                const text = JSON.stringify({ at: Date.now(), view: Object.assign({}, view, { guide_catalog: undefined }) });
                const s = window.sessionStorage;
                let ids = [];
                try { ids = JSON.parse(s.getItem(this.INDEX) || "[]").filter((x) => typeof x === "string"); } catch (e) { ids = []; }
                ids = [id].concat(ids.filter((x) => x !== id));
                if (text.length > this.LIMIT) {
                    s.removeItem(this.PREFIX + id);
                    ids = ids.slice(1);
                } else {
                    ids.slice(this.KEEP).forEach((x) => s.removeItem(this.PREFIX + x));
                    ids = ids.slice(0, this.KEEP);
                    s.setItem(this.PREFIX + id, text);
                }
                s.setItem(this.INDEX, JSON.stringify(ids));
            } catch (err) {
                // Full or refused: drop this notebook's copy rather than keep an old one.
                try { window.sessionStorage.removeItem(this.PREFIX + id); } catch (e) { /* nothing kept */ }
            }
        },
    };

    class Workspace {
        constructor(root) {
            this.root = root;
            this.base = root.dataset.base || "/plugins/scimap";
            API.setBase(this.base);
            this.notebookId = root.dataset.notebookId || "";
            try { this.handoff = JSON.parse(root.dataset.handoff || "{}"); } catch (e) { this.handoff = {}; }
            // `?open=celltypes` (SCIMAP Pro's viewImage(tool="celltypes")): the step the builder opens on,
            // read by scimapBuilder.js once that step's data is in.
            try { window.ScimapOpening = JSON.parse(root.dataset.opening || "{}"); } catch (e) { window.ScimapOpening = {}; }
            this.locals = new Map();
            this.signatures = new Map();
            this.sliding = new Set();
            this.cellNodes = new Map();
            this.results = new Map();
            this.tickers = new Map();
            this.columns = new Map();
            // Clustering's suggested names: the one lookup every legend and table reads (ScimapUi.names).
            if (window.ScimapUi && window.ScimapUi.names) window.ScimapUi.names.source(() => this.view && this.view.names);
            this.pending = new Map();
            this.flushTimer = null;
            this.pollTimer = null;
            this.saveState = "saved";
            const kept = this.keptOpen();
            this.collapsed = !kept.side;
            // Both sidebars open by default (Figure Builder's layout), the
            // right one unless it was closed; a window too narrow for three
            // columns opens it only on demand, as a sheet.
            this.inspectorOpen = kept.inspector;
            // What stands out, and the page out of the assistant's way (scimapFocus.js).
            this.focus = window.ScimapFocus ? new window.ScimapFocus.Focus(this) : null;
            if (this.focus && this.focus.folded) { this.collapsed = true; this.inspectorOpen = false; }
            this.search = "";
            // Prepare's guided setup (scimapSetup.js): the whole page until the
            // data is prepared, and again whenever it is opened.
            this.setupOpen = false;
            this.setupView = null;
            this.destroyed = false;
            this.onKey = (e) => this.key(e);
            this.onFloat = () => this.closeOwnFloating();
            this.onVisibility = () => {
                this.schedulePoll();
                // Back in focus: the working file may have been written by a
                // script meanwhile (ARCHITECTURE-R5-05).
                if (!document.hidden) this.checkOutside();
            };
            this.onHide = () => {
                this.flush();
                if (this.view && !this.stale && !this.destroyed) ViewCache.write(this.notebookId, this.view);
                API.usage(this.notebookId, "left");
            };
            // The page came back whole (the browser's Back): the visit goes on.
            this.onShow = (e) => { if (e.persisted) API.usage(this.notebookId, "back"); };
        }

        // The notebook's own catalogue arrives with every view: the tools that
        // apply to its data, in its words (markers or genes; cells, spots or
        // bins). A tool it leaves out stays known by id, so a step made with
        // it still draws.
        get view() { return this._view; }

        set view(value) {
            this._view = value;
            // Every server answer passes here (apply does not see them all),
            // so the guide reads its state from this one place.
            if (value && window.ScimapGuide) window.ScimapGuide.view(this, value);
            if (!value || !value.catalog || !this.allTools) return;
            this.catalog = value.catalog;
            this.tools = Object.assign({}, this.allTools);
            this.catalog.forEach((c) => c.tools.forEach((t) => { this.tools[t.id] = t; }));
        }

        // -- boot ------------------------------------------------------------

        async boot() {
            document.addEventListener("keydown", this.onKey);
            window.addEventListener("scimap:float", this.onFloat);
            document.addEventListener("visibilitychange", this.onVisibility);
            window.addEventListener("pagehide", this.onHide);
            window.addEventListener("pageshow", this.onShow);
            if (this.handoff && this.handoff.title) {
                this.renderWebsite();
                return;
            }
            // The loader in the template is already on screen; from here the
            // boot's phases move its bar (scimapLoad.js).
            const Load = window.ScimapLoad;
            if (Load) Load.start(this.root);
            // The notebook's view is asked for beside the status and the tools,
            // not after them: on a large file it is the slow one. Opening, it
            // looks for writes made outside Plexora (ARCHITECTURE-R5-05), and
            // brings the guide catalogue so the guide need not ask again.
            const viewing = this.notebookId ? API.view(this.notebookId, true, { guideCatalog: true }) : null;
            this.fresh = viewing ? viewing.then((a) => a.view) : Promise.resolve(null);
            this.fresh.catch(() => null);
            try {
                const [status, tools] = await Promise.all([API.status(), API.tools()]);
                this.status = status.status;
                this.catalog = tools.categories;
                this.tools = {};
                this.catalog.forEach((c) => c.tools.forEach((t) => { this.tools[t.id] = t; }));
                this.allTools = Object.assign({}, this.tools);
                window.ScimapPlots.setPalette(this.status.palette);
            } catch (err) {
                if (Load) Load.stop();
                this.renderError(err);
                return;
            }
            if (Load) Load.phase("status", "Reading the notebook…");
            if (!this.status.install.installed || !this.status.install.compatible) {
                if (Load) Load.stop();
                this.renderMissing();
                return;
            }
            // The license comes first, before the start page too: a new user is asked for it before they
            // choose any data, not refused after (owner, 2026-12-17).
            if (this.needsLicenceChoice()) {
                this.view = this.notebookId ? await this.fresh.catch(() => null) : null;
                if (Load) Load.stop();
                this.renderLicence();
                return;
            }
            if (!this.notebookId) {
                if (Load) Load.stop();
                this.renderNoContext();
                return;
            }
            await this.openNotebook(viewing);
        }

        /** Licensed now (the Add license dialog, or Settings in another tab): on to where the page was going. */
        afterLicensed() {
            this.stopLicenceWatch();
            API.warm().catch(() => null);
            if (this.notebookId) this.openNotebook();
            else { this.clear(); this.renderNoContext(); }
        }

        needsLicenceChoice() {
            // Owner, 2026-12-13: Analyze runs SCIMAP Pro only under its own license (a trial counts).
            return !this.status.licence.licensed;
        }

        /** `viewing`: the boot's request for the view, already under way. The
         *  last view this tab drew of the notebook (ViewCache) is drawn at
         *  once while it comes, then replaced by it; until then nothing is
         *  written (API.hold) and the head says "Updating". */
        async openNotebook(viewing) {
            const Load = window.ScimapLoad;
            const cached = viewing ? ViewCache.read(this.notebookId) : null;
            let drawn = false;
            if (cached && this.drawsFromCache(cached)) {
                this.ready = new Promise((resolve) => { this.settleReady = resolve; });
                API.hold(this.ready);
                this.stale = true;
                // Not `sm-stale`: that is a step's amber "outdated" note (scimap.css), and on the root it painted the
                // whole page amber, with margins, for the moment the cached view showed (owner 2026-12-07).
                this.root.classList.add("is-updating");
                this.draw(cached);
                drawn = true;
            }
            let fresh;
            try {
                // Opening: look for writes made outside Plexora (ARCHITECTURE-R5-05).
                fresh = viewing ? (await viewing).view : await this.loadView(true);
            } catch (err) {
                this.unstale();
                if (Load) Load.stop();
                this.renderError(err);
                return;
            }
            if (drawn && this.sameShell(fresh)) {
                // The drawn steps take the server's answer in place, as a poll's.
                this.unstale();
                this.apply(fresh);
            } else {
                this.unstale();
                this.draw(fresh);
            }
            ViewCache.write(this.notebookId, this.view);
            this.restoreReturn();
            // Back from gating in the viewer with Cell types' Done: that step is recomputed with the gates.
            this.afterRegate();
            // Back from drawing regions in the viewer: what was drawn joins Regions.
            if (window.ScimapRegions && (this.view.working || {}).exists) window.ScimapRegions.afterViewer(this).catch(() => null);
            if (window.ScimapGuide) window.ScimapGuide.attach(this);
            this.schedulePoll();
            this.lookOver();
            this.watchRecords();
            API.warm().catch(() => null);
            // Data another notebook works on: copy it or share it first (D1).
            if (this.view.notebook.data_choice) {
                this.dataChoice();
                return;
            }
            // A notebook made on this page asks Guided or Custom -- once Prepare data is behind it: preparing
            // comes first either way, so the question waits until the setup closes (onboarding audit 2026-12-17).
            if (this.askMode()) {
                window.ScimapWorkflow.chooser(this);
                return;
            }
            // Data the notebook made or saved, whose file has moved since.
            if (!this.setupOpen) this.checkMissingData();
        }

        /** Draw the page for `view`: the setup or the notebook. */
        draw(view) {
            const Load = window.ScimapLoad;
            this.view = view;
            if (Load) Load.phase("view", "Drawing the steps…");
            this.dataCurrent = (this.view.notebook.data_pending || {}).id || this.view.notebook.data_current || "main";
            this.serverCurrent = this.dataCurrent;
            // The data picked in the top bar holds over a reload of this tab, until the server moves on.
            const kept = this.pickedData();
            if (kept) this.dataCurrent = kept;
            this.setupOpen = this.wantsSetup();
            this.renderShell();
            // The setup draws once its data has come (renderSetup reports the
            // "setup" phase); the notebook is drawn now.
            if (!this.setupOpen && Load) {
                Load.phase("setup");
                requestAnimationFrame(() => Load.phase("paint"));
            }
        }

        /** A remembered view is drawn only as the notebook itself: never the
         *  setup, a question asked first (data choice, Guided or Custom), or a
         *  notebook with a step running (its progress is the server's). */
        drawsFromCache(view) {
            const nb = view && view.notebook;
            if (!nb || !Array.isArray(nb.cells) || nb.data_choice) return false;
            const wf = view.workflow || {};
            if (window.ScimapWorkflow && wf.mode === null && !wf.legacy && !wf.error) return false;
            if ((view.running || []).length || nb.cells.some((c) => c.state === "queued" || c.state === "running")) return false;
            const was = this._view;
            this._view = view;
            const setup = this.wantsSetup();
            this._view = was;
            return !setup;
        }

        /** Whether the fresh view draws the same page as the remembered one
         *  did: the notebook (not the setup), on the same data. */
        sameShell(view) {
            if (!view || !view.notebook || this.setupOpen) return false;
            const was = this._view;
            this._view = view;
            const setup = this.wantsSetup();
            this._view = was;
            return !setup && ((view.notebook.data_pending || {}).id || view.notebook.data_current || "main") === this.dataCurrent;
        }

        /** The remembered view has been replaced: writes go out again. */
        unstale() {
            if (!this.stale) return;
            this.stale = false;
            this.root.classList.remove("is-updating");
            if (this.settleReady) this.settleReady();
            this.settleReady = null;
            this.paintSaved();
        }

        // A notebook whose data was never prepared opens on the setup; one that
        // found a working file already (or ran Prepare) opens as the notebook.
        wantsSetup() {
            const w = this.view.working || {};
            const prepare = this.view.notebook.cells.find((c) => c.tool === "prepare");
            if (!prepare) return false;
            // A reload in the middle of the setup comes back to it.
            let open = null;
            try { open = window.sessionStorage.getItem("plexora.scimap.setup." + this.notebookId); } catch (err) { /* private mode */ }
            return Boolean(open) || (!w.exists && prepare.state !== "done");
        }

        async loadView(check) {
            const answer = await API.view(this.notebookId, check);
            this.view = this.keepUnsaved(answer.view);
            return this.view;
        }

        /** A view that first looks for writes made outside Plexora (one stat
         *  on the server; the file is read only when it moved). */
        async checkOutside() {
            if (this.destroyed || !this.view || this.checkingOutside) return;
            this.checkingOutside = true;
            try {
                const answer = await API.view(this.notebookId, true);
                if (!this.destroyed) this.apply(answer.view);
            } catch (err) { /* the next focus looks again */ }
            this.checkingOutside = false;
        }

        destroy() {
            // Kept for this tab's next visit (Back to analysis, a reload): drawn at once while the server answers.
            if (this.view && !this.stale) ViewCache.write(this.notebookId, this.view);
            this.unstale();
            this.destroyed = true;
            if (window.ScimapColors) delete window.ScimapColors;
            if (window.ScimapGuide) window.ScimapGuide.detach(this);
            this.flush();
            clearTimeout(this.pollTimer);
            clearTimeout(this.recordsTimer);
            clearTimeout(this.lookTimer);
            this.tickers.forEach((t) => clearInterval(t));
            document.removeEventListener("keydown", this.onKey);
            window.removeEventListener("scimap:float", this.onFloat);
            document.removeEventListener("visibilitychange", this.onVisibility);
            window.removeEventListener("pagehide", this.onHide);
            window.removeEventListener("pageshow", this.onShow);
            API.usage(this.notebookId, "left");
            if (this.onResize) window.removeEventListener("resize", this.onResize);
            if (this.inspector) this.inspector.destroy();
            if (this.assistant) this.assistant.destroy();
            if (this.follow) this.follow.destroy();
            if (this.focus) this.focus.destroy();
            if (this.cue) this.cue.destroy();
            // A sheet open as the page goes is closed as a sheet (its own close hooks run: the builder keeps its
            // tree and forgets an unanswered choice), not left behind for the next visit.
            if (window.ScimapSheet && window.ScimapSheet.current) {
                try { window.ScimapSheet.current.close({ leaving: true, instant: true }); } catch (err) { /* already gone */ }
            }
            this.closeFloating();
        }

        // -- page-wide states --------------------------------------------------

        clear() {
            // The sidebar's step tracking watches the column being torn down.
            if (this.follow) { this.follow.destroy(); this.follow = null; }
            // An open sheet (the Cell Type Builder, Subsets, View data) outlives the page drawn again under it
            // (the boot's fresh view after the remembered one): torn down with the page, it was gone without
            // being closed, and the builder's next open drew into it, a blank page (owner 2026-12-17).
            const sheets = [...this.root.children].filter((n) => n.matches(".sm-sheet, .sm-sheet-scrim"));
            sheets.forEach((n) => n.remove());
            this.root.innerHTML = "";
            if (sheets.length) {
                // Put back over the page once it is drawn (draw and render* append synchronously after clear).
                queueMicrotask(() => {
                    if (this.destroyed) return;
                    sheets.forEach((n) => this.root.append(n));
                    const body = this.root.querySelector(".sm-body");
                    if (body && window.ScimapSheet && window.ScimapSheet.current) body.inert = true;
                });
            }
            this.cellNodes.clear();
            this.signatures.clear();
            // The loader stays on screen until the boot's last phase.
            if (window.ScimapLoad) window.ScimapLoad.keep(this.root);
        }

        header(kind, options) {
            const o = options || {};
            if (o.notebook && this.view && this.view.notebook && kind !== "none") return this.notebookHeader(o);
            // Beside a notebook the brand stands at the foot of the tool
            // list; a page without that list keeps it here.
            const parts = o.notebook ? [] : [
                h("div.sm-brand", null, window.ScimapIcons.mark(), h("span.sm-brand-name", null, "SCIMAP Pro")),
                h("span.sm-vrule"),
            ];
            const context = this.view && this.view.notebook && this.view.notebook.context;
            if (context && kind !== "none") {
                const w = this.view.working || {};
                const meta = context.kind === "dataset"
                    ? context.projects.length + " projects" + (w.exists ? " · " + n(w.n_cells) + " cells" : "")
                    : (w.exists ? n(w.n_cells) + " cells · " + (w.images || []).length + ((w.images || []).length === 1 ? " image" : " images") : "Not prepared yet");
                // C10 (BEGINNER-05): always a switcher (projectPicker).
                const chip = h("button.sm-chip-btn.sm-proj-chip", {
                    type: "button", "aria-haspopup": "menu", "aria-label": context.name + ": switch project or dataset",
                    onclick: (e) => this.projectPicker(e.currentTarget),
                }, icon(context.kind === "dataset" ? "layers" : "image"),
                h("span.sm-chip-name", null, context.name),
                h("span.sm-kind.sm-kind-" + context.kind, null, context.kind === "dataset" ? "Dataset" : "Project"),
                h("span.sm-chip-meta", null, meta),
                icon("chevD", "sm"));
                parts.push(chip);
            } else {
                parts.push(h("span", { style: { fontSize: "13px", color: "var(--text-muted)" } }, "No project open"));
            }
            // Whether the notebook is saved, beside what it is about.
            if (o.notebook && this.view) {
                this.savedNode = h("span.sm-saved", { role: "status", "aria-live": "polite" });
                this.paintSaved();
                parts.push(this.savedNode);
            }
            parts.push(h("span.sm-spacer"));
            // The notebook leads the actions; a dataset is made from the File
            // menu or managed from its chip.
            if (o.notebook && this.view) {
                const guide = window.ScimapGuide ? window.ScimapGuide.headerButton(this) : null;
                if (guide) parts.push(guide);
                parts.push(h("button.sm-chip-btn", { type: "button", "aria-haspopup": "menu",
                    onclick: (e) => this.notebookMenu(e.currentTarget) },
                icon("book"), h("span.sm-chip-name", null, this.view.notebook.title), icon("chevD", "sm")));
                parts.push(h("span.sm-vrule"));
            }
            if (o.actions && context && !this.setupOpen) {
                parts.push(button("Save data", { icon: "save", onclick: () => this.saveDataDialog() }));
            }
            if (context && kind !== "none") {
                parts.push(button("Image viewer", { kind: "primary", icon: "image", onclick: () => this.openViewer() }));
            }
            if (o.notebook && !this.setupOpen) {
                this.inspectorButton = iconButton("panelOpen", "Plot sidebar (])", () => this.toggleInspector(), "is-box");
                this.inspectorButton.classList.add("sm-insp-toggle");
                this.paintInspectorButton();
                parts.push(this.inspectorButton);
            }
            return h("header.sm-header", null, parts);
        }

        // -- the notebook's top bar ------------------------------------------------
        //
        // Three tracks, as Figure Builder's edit bar: what the notebook is
        // about on the left, the data tools in the middle (on equal outer
        // tracks, so the middle stays centred whatever the ends hold), and
        // the notebook, the viewer and the plot sidebar on the right. Each
        // action is in one place only: Save data is in the notebook's menu
        // (the cog), the Guide at the foot of the plot sidebar.

        notebookHeader(o) {
            const context = this.view.notebook.context;
            const w = this.view.working || {};
            // C10 (BEGINNER-05): always a switcher (projectPicker).
            const chip = h("button.sm-chip-btn.sm-proj-chip", {
                type: "button", "aria-haspopup": "menu", "aria-label": context.name + ": switch project or dataset",
                onclick: (e) => this.projectPicker(e.currentTarget),
            }, icon(context.kind === "dataset" ? "layers" : "image"),
            // The icon says dataset or project; the data picker in the middle says which data is in use.
            h("span.sm-chip-name", { "data-tooltip": context.name.length > 24 ? context.name : null }, context.name),
            this.statsNode(),
            icon("chevD", "sm"));
            this.savedNode = h("span.sm-saved", { role: "status", "aria-live": "polite" });
            this.paintSaved();
            const left = h("div.sm-head-side", null, chip, this.savedNode);

            const middle = h("div.sm-head-tools", { role: "toolbar", "aria-label": "Data" });
            if (!this.setupOpen) {
                const ready = Boolean(w.exists);
                const tbtn = (label, glyph, onclick, extra) => {
                    const x = extra || {};
                    const b = h("button.sm-tbtn", { type: "button", "aria-label": x.aria || label,
                        "data-tooltip": x.disabled ? "Prepare the data first" : (x.tip || null),
                        "data-tooltip-placement": "bottom", disabled: x.disabled || null,
                        "aria-haspopup": x.menu ? "dialog" : null, onclick },
                    icon(glyph, "sm"), h("span.sm-tbtn-label", null, label), x.menu ? h("span.sm-tbtn-chev", null, icon("chevD", "xs")) : null);
                    if (x.className) b.classList.add(...x.className.split("."));
                    if (x.guide) b.setAttribute("data-guide", x.guide);
                    return b;
                };
                const shown = this.dataEntry();
                this.followDataView(shown);
                middle.append(
                    tbtn(shown ? shown.name : "All cells", shown && shown.kind !== "main" ? "filter" : "database",
                        (e) => this.pickData(e.currentTarget),
                        { menu: true, disabled: !ready, className: shown && shown.building ? "is-data.is-building" : "is-data",
                            aria: "Data: " + (shown ? shown.name : "All cells") + (shown && shown.building ? ", being made" : ""),
                            tip: shown && shown.building ? shown.name + " is being made; it is the data in use"
                                : this.dataPickerStep() ? "The data the selected step works on" : "The data new steps start on" }),
                    h("span.sm-tbar-rule", { "aria-hidden": "true" }),
                    tbtn("View data", "fileTable", (e) => this.openDataView(e.currentTarget), { disabled: !ready, guide: "tool:dataview",
                        tip: "See what is in the data. Nothing here changes it" }),
                    tbtn("ROIs", "map", (e) => (window.ScimapRegionSheet && window.ScimapRegionSheet.current
                        ? window.ScimapRegionSheet.current.close() : window.ScimapRegions.menu(this, e.currentTarget)), { disabled: !ready, guide: "tool:regions",
                        tip: "Draw, import or choose the ROIs that label cells" }),
                    tbtn("Subsets", "filter", (e) => this.openSubsets(e.currentTarget), { disabled: !ready, guide: "tool:subset",
                        tip: "Subsets of the cells, by any column, marker, gate or shape" }));
                this.markRois(middle);
            }

            // Right: the notebook's own menu behind one cog (its name, the others on this data, Save data, files), then
            // the viewer. Data settings live in Prepare's head, with the data they set.
            const right = h("div.sm-head-side.sm-head-end", null,
                h("button.sm-tbtn.is-icon.sm-nb-menu", { type: "button", "aria-haspopup": "menu",
                    "aria-label": "Notebook menu: " + this.view.notebook.title, "data-tooltip": "Notebook and data",
                    "data-tooltip-placement": "bottom", onclick: (e) => this.notebookMenu(e.currentTarget) },
                icon("cog", "sm")),
                h("span.sm-vrule"),
                button("Image viewer", { kind: "primary", icon: "image", onclick: () => this.openViewer() }));
            this.inspectorButton = null;
            if (!this.setupOpen) {
                this.inspectorButton = iconButton("panelOpen", "Plot sidebar (])", () => this.toggleInspector(), "is-box");
                this.inspectorButton.classList.add("sm-insp-toggle");
                this.paintInspectorButton();
                right.append(this.inspectorButton);
            }
            return h("header.sm-header.is-tracks", null, left, middle, right);
        }

        /** Draw the top bar again (the selected step changed what it reports). */
        paintHeader() {
            const node = this.root.querySelector(".sm-header");
            if (!node || !this.view) return;
            const fresh = this.header("project", { notebook: true, actions: true });
            node.replaceWith(fresh);
            if (window.ScimapLoad) window.ScimapLoad.under(fresh);
            if (this.flashDataPicker) {
                // The data new steps use just changed (a Subset was made): the picker lights up once.
                this.flashDataPicker = false;
                const pick = fresh.querySelector(".sm-tbtn.is-data");
                if (pick) {
                    pick.classList.add("is-changed");
                    setTimeout(() => pick.classList.remove("is-changed"), 1600);
                }
            }
        }

        /** The selected step, when it is one that works on data (not Prepare). */
        selectedStepForData() {
            const cell = this.selectedId && this.view.notebook.cells.find((c) => c.id === this.selectedId);
            return cell && cell.tool !== "prepare" ? cell : null;
        }

        /** The data a Subset step made, or is making since it was chosen for analysis; null for any other step. */
        madeByStep(cell) {
            if (!cell || cell.tool !== "subset") return null;
            if (cell.run && cell.run.status === "done") return ((cell.run.effective || {}).data || {}).id || null;
            const pending = this.view.notebook.data_pending;
            return pending && pending.cell_id === cell.id ? pending.id : null;
        }

        /** The step whose data the top bar's picker sets, or null when it sets the data new steps start on.
         *  A Subset step that made data puts that data in the top bar, so its picker is the data new steps
         *  start on, the subset listed and ticked; what the subset is made from is on the step's own chip. */
        dataPickerStep() {
            const cell = this.selectedStepForData();
            return cell && !this.madeByStep(cell) ? cell : null;
        }

        /** The data object the top bar reports: the selected step's, else the one new steps start on. */
        dataEntry() {
            const data = this.view.data || [];
            const cell = this.selectedStepForData();
            // A finished Subset reports the data it made, so the top bar switches to it; one chosen for
            // analysis and still being made reports it already. Other data picked in the top bar since
            // (`dataPickedOver`) is then the data new steps start on, and the top bar says so.
            const made = this.madeByStep(cell);
            const current = this.dataCurrent || this.view.notebook.data_current || "main";
            const id = made ? (this.dataPickedOver === cell.id ? current : made)
                : (cell ? (cell.data_id || "main") : current);
            return this.dataById(id) || data.find((d) => d.id === "main") || null;
        }

        /** A data object of the view by id; the subset chosen for analysis and still being made
         *  (`notebook.data_pending`) is one too, marked `building`. */
        dataById(id) {
            const found = (this.view.data || []).find((d) => d.id === id);
            if (found) return found;
            const pending = this.view.notebook.data_pending;
            return pending && pending.id === id
                ? { id: pending.id, name: pending.name, kind: "subset", building: true, cell_id: pending.cell_id } : null;
        }

        /** Short: "4 images · 352K cells" of the data in use (its name is in the data picker); the rest on hover. */
        statsNode() {
            const F = window.ScimapFormat;
            const w = this.view.working || {};
            const context = this.view.notebook.context;
            const out = h("span.sm-chip-meta.sm-head-stats");
            if (!w.exists) {
                out.append(F.countNode((context.projects || []).length, "image"), " · not prepared");
                return out;
            }
            const total = w.n_cells;
            const images = (w.images || []).length;
            const entry = this.dataEntry();
            if (!entry || entry.kind === "main") {
                out.append(F.countNode(images, "image"), " · ", F.countNode(total, "cell"));
                return out;
            }
            if (entry.building) {
                out.append("being made…");
                out.setAttribute("data-tooltip", entry.name + " is being made: new steps start on it once it is ready");
                out.setAttribute("data-tooltip-placement", "bottom");
                return out;
            }
            const some = entry.images ? entry.images.length : (entry.n_images !== undefined ? entry.n_images : images);
            out.append(F.countNode(some, "image"), " · ", F.countNode(entry.n_cells, "cell"));
            out.setAttribute("data-tooltip", entry.name + ": " + Number(entry.n_cells).toLocaleString() + " of "
                + Number(total).toLocaleString() + " cells, " + some + " of " + images + " images");
            out.setAttribute("data-tooltip-placement", "bottom");
            return out;
        }

        /** The data picked in the top bar in this tab: said again on a reload, dropped once other data became current. */
        pickedData(id) {
            const key = "plexora.scimap.data." + this.notebookId;
            try {
                if (id) { window.sessionStorage.setItem(key, JSON.stringify({ id, server: this.serverCurrent })); return id; }
                const kept = JSON.parse(window.sessionStorage.getItem(key) || "null");
                return kept && kept.server === this.serverCurrent
                    && (this.view.data || []).some((d) => d.id === kept.id && !d.missing) ? kept.id : null;
            } catch (e) { return null; }
        }

        /** The data picker: switches the selected step's data, or the data new steps start on. */
        pickData(anchor) {
            const data = (this.view.data || []).filter((d) => !d.missing);
            const cell = this.dataPickerStep();
            const subset = cell ? null : this.selectedStepForData();
            const own = cell && cell.tool === "subset" ? "d_" + cell.id : null;
            const shown = this.dataEntry();
            const F = window.ScimapFormat;
            const items = data.filter((d) => d.id !== own).map((d) => ({ value: d.id,
                label: d.name + (d.n_cells ? " · " + F.count(d.n_cells) + " cells" : "") }));
            window.ScimapUi.pickList(anchor, {
                title: cell ? "Data for step " + String(this.view.notebook.cells.indexOf(cell) + 1).padStart(2, "0") + ", " +
                    window.ScimapFunction.toolOf(cell, this.tools).name : "Data new steps start on",
                noun: "data", items, value: shown ? shown.id : "main", width: 300,
                onChange: async (id) => {
                    this.dataCurrent = id;
                    if (cell) await this.op({ op: "set_data", id: cell.id, data_id: id });
                    else {
                        // A selected Subset step's own data no longer speaks for the top bar: the pick does.
                        if (subset) this.dataPickedOver = subset.id;
                        this.pickedData(id);
                        this.paintHeader();
                        if (this.inspector) { this.inspector.ctx = this.ctx(); this.inspector.paint(); }
                    }
                },
            });
        }

        /** Regions and Subset, from the top bar: focus the step if there is one to go to, else add it. */
        openHelper(tool) {
            const cells = this.view.notebook.cells.filter((c) => c.tool === tool);
            const target = tool === "regions" ? cells[cells.length - 1]
                : cells.find((c) => c.state === "idle" && !Cells().shownRun(c));
            if (target) {
                const go = () => { this.select(target.id); this.focusCell(target.id, true); };
                if (target.collapsed) this.op({ op: "set_collapsed", id: target.id, collapsed: false }).then(go);
                else go();
                return;
            }
            this.pickTool(tool);
        }

        /** Subsets (scimapSubsetSheet.js): the tree of subsets on the sheet. With a SCIMAP Pro that cannot
         *  count a tree (before 0.1.35), the Subset step's own form, as before. `node` selects one. */
        /** `add`: `{data, column, value}`, a subset to start of that data. */
        openSubsets(origin, node, add) {
            const Sheet = window.ScimapSubsetSheet;
            // The top bar's button closes the sheet it opened (owner 2026-12-04).
            if (Sheet && Sheet.current && origin && !node) { Sheet.current.close(); return; }
            if (!Sheet || !Sheet.available(this)) {
                const why = (this.view.subsets || {}).why;
                if (why) this.toast(why);
                this.openHelper("subset");
                return;
            }
            if (add && Sheet.current) Sheet.current.close();
            Sheet.open(this, { origin, node, add });
        }

        /** Edit data settings: the page's one dialog (scimapChecks.js
         *  ScimapSettings): positions, image matching, unmeasured values.
         *  `target` focuses a part ("coords", "images", "policy"), as a
         *  refusal's `action.target` names it. */
        openDataSettings(target) {
            this.closeFloating();
            if (!window.ScimapSettings || typeof window.ScimapSettings.open !== "function") {
                this.toast("Edit data settings is not available on this page.");
                return;
            }
            window.ScimapSettings.open(this, target ? { focus: target } : {});
        }

        /** View data follows the top bar: when the top bar names other data (another step selected,
         *  other data picked), an open View data switches to it. A pick made in View data's own
         *  switcher holds until the top bar changes. Data still being made is not followed. */
        followDataView(shown) {
            const id = shown && !shown.building ? shown.id : null;
            if (!id || id === this.barDataId) return;
            this.barDataId = id;
            const viewer = window.ScimapData && window.ScimapData.current;
            if (viewer && viewer.dataId !== id) viewer.switchTo(id);
        }

        /** View data (scimapData.js): the AnnData drawn as itself, on the data
         *  the top bar names. */
        openDataView(origin) {
            if (!window.ScimapData || typeof window.ScimapData.open !== "function") {
                this.toast("View data is not available on this page.");
                return;
            }
            // A second press closes it, as ROIs and Subsets do.
            if (window.ScimapData.current) { window.ScimapData.current.close(); return; }
            const shown = this.dataEntry();
            window.ScimapData.open(this, { dataId: shown ? shown.id : "main", origin });
        }

        /** Guided or Custom: the chooser's answer, and "Switch to Custom analysis". */
        chooseMode(mode) {
            return window.ScimapWorkflow ? window.ScimapWorkflow.chooseMode(this, mode) : null;
        }

        renderWebsite() {
            this.clear();
            const notice = this.handoff;
            const actions = h("div.sm-card-actions");
            const card = h("div.sm-card", null,
                h("div.sm-card-icon", null, icon("lock")),
                h("h1", null, notice.why || "Currently available only in the Plexora desktop app."),
                h("p.sm-lede", null, "SCIMAP runs SCIMAP Pro on your computer, next to your data. Open this project in the desktop app to start a notebook."),
                actions);
            this.root.append(this.header("none"), h("div.sm-state-page", null, card));
            if (window.PlexoraWebHandoff && typeof window.PlexoraWebHandoff.render === "function") {
                try {
                    window.PlexoraWebHandoff.render(actions, notice);
                    return;
                } catch (err) { /* fall back to plain links */ }
            }
            actions.append(
                h("a.sm-btn.sm-btn-primary", { href: "plexora://open" }, "Open in Desktop App"),
                h("a.sm-btn", { href: "https://plexoraapp.com/download", target: "_blank", rel: "noopener" }, "Get the Desktop App"));
        }

        renderError(err) {
            this.clear();
            this.root.append(this.header("none"), h("div.sm-state-page", null, h("div.sm-card", null,
                h("h1", null, "SCIMAP could not open"),
                h("p.sm-lede", null, err && err.message ? err.message : String(err)),
                h("div.sm-card-actions", null, button("Try again", { kind: "primary", icon: "refresh", onclick: () => window.location.reload() })))));
        }

        renderMissing() {
            this.clear();
            const install = this.status.install;
            const desktop = this.status.desktop;
            const card = h("div.sm-card", null,
                h("div.sm-card-icon", null, icon("warning")),
                h("h1", null, install.installed ? "This SCIMAP Pro is too old for SCIMAP" : "SCIMAP Pro is not installed in this copy of Plexora"),
                h("p.sm-lede", null, "SCIMAP needs SCIMAP Pro, which the desktop app includes. Reinstall the app; your notebooks and results are kept."),
                h("div.sm-card-actions", null,
                    desktop ? h("a.sm-btn.sm-btn-primary", { href: "https://plexoraapp.com/download", target: "_blank", rel: "noopener" }, "Get the desktop app") : null,
                    button("Check again", { icon: "refresh", onclick: () => window.location.reload() })),
                desktop ? null : h("div.sm-card-rule"),
                desktop ? null : h("div", { style: { display: "flex", flexDirection: "column", gap: "6px" } },
                    h("strong", { style: { fontSize: "13px", color: "var(--sm-ink)" } }, "Running Plexora from Python?"),
                    h("p", { style: { color: "var(--text-secondary)" } }, "Install SCIMAP Pro into the same environment, then restart Plexora."),
                    h("div.sm-details", null, install.hint),
                    install.installed ? h("p.sm-muted", { style: { fontSize: "12px" } },
                        "Found SCIMAP Pro " + install.version + "; it is older than " + install.minimum + ". The same command updates it.") : null));
            this.root.append(this.header("none"), h("div.sm-state-page", null, card));
        }

        // Nothing open: the start page (scimapStart.js) -- a new cell table,
        // what is already in Plexora, and the recent notebooks.
        renderNoContext() {
            this.startPage = window.ScimapStart.render(this);
        }

        renderLicence() {
            this.clear();
            const lic = this.status.licence;
            const tell = (event) => window.PlexoraPro?.tell?.(event, "notebook.book.create");
            // Once a visit: the card is drawn again when a license was added and does not unlock.
            if (!this.lockTold) { this.lockTold = true; tell("locked"); }
            const card = h("div.sm-card", null,
                h("div", { style: { display: "flex", alignItems: "center", gap: "12px" } }, window.ScimapIcons.mark(),
                    h("h1", null, "SCIMAP Pro")),
                h("p", null, "Single-cell and spatial analysis of multiplexed imaging data."),
                h("p.sm-lede", null, lic.tier === "expired" ? "Your SCIMAP Pro license has ended."
                    : lic.tier === "invalid" ? "The SCIMAP Pro license on this computer could not be verified."
                        : "Analyze runs SCIMAP Pro, a separate product with its own license."),
                h("div.sm-card-actions", null,
                    button("Add license", { kind: "primary", icon: "key", onclick: () => { tell("lock_clicked"); this.licenceDialog(); } }),
                    button("Start a 30-day trial", { onclick: () => { tell("lock_clicked"); this.startTrial(); } }),
                    h("a.sm-btn", { href: lic.purchase_url, target: "_blank", rel: "noopener",
                        onclick: () => { tell("lock_clicked"); tell("checkout"); } },
                        icon("external"), h("span", null, "Purchase license"))),
                h("p.sm-muted", { style: { fontSize: "12px" } }, "Already licensed in SCIMAP Pro on this computer? Plexora finds that license on its own. "
                    + "It can also be added under Settings, Account."));
            this.root.append(this.header("project"), h("div.sm-state-page", null, card));
            this.watchLicence();
        }

        /** While the license card shows, coming back to the tab reads the license again: one added on
         *  Settings, in a notebook, or by Plexora's Connect opens the page with no reload. */
        watchLicence() {
            if (this.licenceWatch) return;
            const check = async () => {
                if (document.visibilityState === "hidden" || !this.needsLicenceChoice()) return;
                try {
                    const state = (await API.licence()).licence;
                    if (!state || !state.licensed || !this.needsLicenceChoice()) return;
                    this.status.licence = state;
                    this.stopLicenceWatch();
                    this.afterLicensed();
                } catch (_) { /* the card stays */ }
            };
            this.licenceWatch = check;
            window.addEventListener("focus", check);
            document.addEventListener("visibilitychange", check);
        }

        stopLicenceWatch() {
            if (!this.licenceWatch) return;
            window.removeEventListener("focus", this.licenceWatch);
            document.removeEventListener("visibilitychange", this.licenceWatch);
            this.licenceWatch = null;
        }

        // -- the notebook ------------------------------------------------------

        renderShell() {
            if (this.setupOpen) {
                this.renderSetup();
                return;
            }
            this.clear();
            const nb = this.view.notebook;
            if (window.ScimapImagePick) window.ScimapImagePick.bind(this);
            // The Subsets sheet was open when the page was reloaded: it opens again (scimapSubsetSheet.js).
            if (!this.subsetsRestored && window.ScimapSubsetSheet && !this.setupOpen) {
                this.subsetsRestored = true;
                setTimeout(() => { if (!this.destroyed) window.ScimapSubsetSheet.restore(this); }, 300);
            }
            // So was the ROIs sheet (scimapRegions.js): at once, not after the server's answer (afterViewer then finds it open).
            if (!this.regionsRestored && window.ScimapRegions && !this.setupOpen && (this.view.working || {}).exists) {
                this.regionsRestored = true;
                setTimeout(() => { if (!this.destroyed) window.ScimapRegions.reopenSheet(this); }, 300);
            }
            // So was View data (scimapData.js), on its data and tab.
            if (!this.dataViewRestored && window.ScimapData && window.ScimapData.restore && !this.setupOpen) {
                this.dataViewRestored = true;
                setTimeout(() => { if (!this.destroyed) window.ScimapData.restore(this); }, 300);
            }
            // So was the QC review (scimapQc.js).
            if (!this.qcRestored && window.ScimapQc && !this.setupOpen) {
                this.qcRestored = true;
                setTimeout(() => { if (!this.destroyed) window.ScimapQc.restore(this); }, 300);
            }
            const top = this.header("project", { notebook: true, actions: true });
            this.root.append(top);
            if (window.ScimapLoad) window.ScimapLoad.under(top);
            this.sidebar = h("aside.sm-sidebar", { "aria-label": "Analysis tools" });
            this.main = h("main.sm-main");
            this.column = h("div.sm-column");
            this.column.addEventListener("mousedown", (e) => {
                const node = e.target.closest && e.target.closest("[data-cell]");
                if (node) {
                    this.pressTarget = e.target;
                    this.select(node.dataset.cell);
                    this.pressTarget = null;
                }
            });
            this.main.append(this.column);
            // The questions the notebook asks (scimapQuestions.js), and the message box under the steps.
            if (window.ScimapQuestions && !this.questions) this.questions = new window.ScimapQuestions.Questions(this);
            if (window.ScimapAssistant) window.ScimapAssistant.attach(this);
            // The plot sidebar follows the step in view; the rail of steps at the column's edge (scimapFollow.js).
            if (window.ScimapFollow) {
                this.follow = new window.ScimapFollow.Follow(this);
                this.follow.attach(this.main, this.column);
            }
            if (window.ScimapCue && !this.cue) this.cue = new window.ScimapCue.Cue(this);
            this.bodyNode = h("div.sm-body", null, this.sidebar, this.main);
            this.root.append(this.bodyNode);
            if (this.focus) this.focus.attach(this.bodyNode);
            this.paintSidebar();
            this.paintColumn();
            if (this.inspectorOpen) {
                window.ScimapViews.setPicking(true);
                this.mountInspector();
            }
        }

        // -- Prepare's guided setup (scimapSetup.js) ----------------------------

        renderSetup(step) {
            this.clear();
            if (this.inspector) {
                this.inspector.destroy();
                this.inspector = null;
                window.ScimapViews.setPicking(false);
            }
            this.inspectorButton = null;
            this.sidebar = null;
            this.column = null;
            this.titleRow = null;
            this.afterNode = null;
            this.emptyNode = null;
            this.painted = false;
            const top = this.header("project", { notebook: true });
            this.root.append(top);
            if (window.ScimapLoad) window.ScimapLoad.under(top);
            const main = h("main.sm-setup", { "aria-label": "Prepare data" });
            this.bodyNode = h("div.sm-body.is-setup", null, main);
            this.root.append(this.bodyNode);
            if (!this.setupView) this.setupView = new window.ScimapSetup.Setup(this);
            const Load = window.ScimapLoad;
            if (Load && Load.active()) Load.phase("view", "Reading the data…");
            this.setupView.mount(main, step).catch((err) => this.toast(err.message)).then(() => {
                if (Load && Load.active()) {
                    Load.phase("setup");
                    requestAnimationFrame(() => Load.phase("paint"));
                }
            });
        }

        async openSetup(step) {
            await this.flush();
            this.closeFloating();
            this.setupOpen = true;
            if (this.setupView && step) this.setupView.state.step = null;
            this.renderSetup(step);
        }

        /** Whether to ask Guided or Custom now: never chosen, and the Prepare setup is not open. */
        askMode() {
            const wf = this.view.workflow || {};
            return Boolean(window.ScimapWorkflow && wf.mode === null && !wf.legacy && !wf.error && !this.setupOpen);
        }

        closeSetup(options) {
            const o = options || {};
            const wanted = this.wantedTool;
            this.wantedTool = null;
            if (this.setupView) this.setupView.unmount();
            this.setupOpen = false;
            this.stopTicker("setup");
            window.ScimapSetup.remember(this.notebookId, null);
            if (o.done && this.setupView) this.setupView.state.step = null;
            this.renderShell();
            if (this.bodyNode && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
                this.bodyNode.classList.add("is-arriving");
                requestAnimationFrame(() => requestAnimationFrame(() => this.bodyNode && this.bodyNode.classList.remove("is-arriving")));
            }
            if (o.done) {
                const prepare = this.view.notebook.cells.find((c) => c.tool === "prepare");
                if (prepare && !prepare.collapsed && this.view.notebook.cells.length === 1) {
                    this.op({ op: "set_collapsed", id: prepare.id, collapsed: true });
                }
            }
            if (wanted && (this.view.availability[wanted] || {}).enabled) this.pickTool(wanted);
            // The question the setup held back (askMode), now that it is closed.
            if (this.askMode()) window.ScimapWorkflow.chooser(this);
        }

        // -- the plot sidebar (scimapInspector.js) -----------------------------

        mountInspector() {
            if (!this.bodyNode) return;
            if (!this.inspector) this.inspector = new window.ScimapInspector.Inspector(this.ctx());
            this.inspector.ctx = this.ctx();
            this.inspector.paint();
            if (this.follow) this.follow.opened();
            if (!this.scrim) {
                this.scrim = h("div.sm-insp-scrim", { "aria-hidden": "true", onclick: () => this.closeInspector() });
            }
            this.bodyNode.append(this.scrim, this.inspector.root);
            this.bodyNode.classList.add("has-inspector");
            this.reflow();
            if (!this.onResize) {
                this.onResize = () => {
                    const was = this.narrow;
                    this.layoutInspector();
                    // The window was made narrow with the sidebar open: as a sheet it would cover the steps and the
                    // message box, so it folds, and comes back with the room. Its button opens it meanwhile.
                    if (this.narrow && !was && this.inspectorOpen) {
                        this.closeInspector({ forWidth: true });
                    } else if (!this.narrow && was && this.foldedForWidth && !this.inspectorOpen) {
                        this.openInspector();
                    }
                };
                window.addEventListener("resize", this.onResize);
            }
            this.layoutInspector();
        }

        // Under 1180 px the sidebar opens over the steps, as a sheet.
        layoutInspector() {
            if (!this.bodyNode) return;
            this.narrow = window.innerWidth < 1180;
            this.bodyNode.classList.toggle("is-narrow", this.narrow);
        }

        // The steps' column changed width (a sidebar opened or closed): plotly
        // sizes its plots on the window's resize, so tell it.
        reflow() {
            if (this.reflowing) return;
            this.reflowing = true;
            requestAnimationFrame(() => requestAnimationFrame(() => {
                this.reflowing = false;
                document.querySelectorAll("#sm_workspace .sm-plotly").forEach((plot) => {
                    if (window.Plotly && plot.isConnected && plot.offsetParent) window.Plotly.Plots.resize(plot);
                });
            }));
        }

        /** The sidebars as the person last left them, where the window has room for them. */
        keptOpen() {
            return { side: store(SIDEBAR_KEY) !== "collapsed" && window.innerWidth >= 1100,
                inspector: store(INSPECTOR_KEY) !== "closed" && window.innerWidth >= 1180 };
        }

        openInspector(section) {
            if (this.focus) this.focus.chose("inspector");
            this.foldedForWidth = false;
            this.inspectorOpen = true;
            store(INSPECTOR_KEY, "open");
            window.ScimapViews.setPicking(true);
            this.mountInspector();
            this.paintInspectorButton();
            if (this.focus) this.focus.paintStrip();
            if (section && this.inspector) this.inspector.openSection(section);
        }

        /** `keep`: folded by the page itself, so the person's own choice of open or closed stays as it was.
         *  `forWidth`: folded for the window's width, it is still the person's choice to have it open. */
        closeInspector(options) {
            if (this.focus) this.focus.chose("inspector");
            this.inspectorOpen = false;
            this.foldedForWidth = Boolean(options && options.forWidth);
            if (!(options && options.keep) && !this.foldedForWidth) store(INSPECTOR_KEY, "closed");
            window.ScimapViews.setPicking(false);
            if (this.inspector) {
                this.inspector.destroy();
                this.inspector = null;
            }
            if (this.scrim) this.scrim.remove();
            if (this.bodyNode) this.bodyNode.classList.remove("has-inspector");
            this.paintInspectorButton();
            if (this.focus) this.focus.paintStrip();
            this.reflow();
        }

        toggleInspector() {
            if (this.inspectorOpen) {
                this.closeInspector();
                return;
            }
            // Opened from the header with nothing chosen: the selected step's
            // first plot, else the empty state.
            const views = window.ScimapViews;
            if (!views.current() && this.selectedId && views.firstPanel(this.selectedId)) {
                views.select(this.selectedId, views.firstPanel(this.selectedId));
            }
            this.openInspector();
        }

        inspect(cellId, panelId, section) {
            // Customize or How to read this on a plot pins the sidebar to it.
            if (cellId && panelId && this.follow) this.follow.pinTo(cellId, panelId);
            if (cellId && panelId) window.ScimapViews.select(cellId, panelId);
            if (this.inspectorOpen && !section) {
                // Customize on the plot the sidebar already shows closes it.
                const cur = window.ScimapViews.selected();
                if (cur && cur.cellId === cellId && cur.panelId === panelId && this.lastInspected === cellId + "/" + panelId) {
                    this.lastInspected = null;
                    this.closeInspector();
                    return;
                }
            }
            this.lastInspected = cellId + "/" + panelId;
            if (section === "read") this.helpOpened();
            this.openInspector(section);
        }

        /** The reading help was opened by the person. Its button can open the section too: that is one opening. */
        helpOpened() {
            window.PlexoraTelemetry?.useOnce?.("notebook.help.open", null, 500);
        }

        // How to read this (C7): the step's first plot in the sidebar, on its
        // reading help, beside the plot and never over it (PR-7).
        readHelp(cellId) {
            const views = window.ScimapViews;
            const first = views.selected() && views.selected().cellId === cellId ? views.selected().panelId : views.firstPanel(cellId);
            if (this.selectedId !== cellId) this.select(cellId);
            // Under 1180 px the sidebar would open over the steps: the help
            // folds open under the step's line instead (PR-7).
            if (window.innerWidth < 1180 && first && window.ScimapReading) {
                const s = views.step(cellId);
                const panel = s && s.panels.find((p) => p.id === first);
                const help = panel && views.viewOf(s, panel.view).how_to_read;
                const node = this.cellNodes.get(cellId);
                const line = node && node.querySelector(".sm-read-line");
                if (help && line) {
                    const open = line.nextElementSibling && line.nextElementSibling.classList.contains("sm-read-inline");
                    if (open) line.nextElementSibling.remove();
                    else {
                        this.helpOpened();
                        // WP19: "In your result" first, as in the sidebar.
                        const yours = h("div.sm-read-yours");
                        line.after(h("div.sm-read-inline", null, yours, window.ScimapReading.panel(help)));
                        views.entryOf(s, panel).then((entry) => {
                            const made = window.ScimapReading.inResult(entry && entry.in_result, {
                                focus: (target) => views.focus(cellId, panel.id, target),
                                clear: () => views.focus(cellId, panel.id, null),
                            });
                            if (made) yours.append(made);
                        }).catch(() => {});
                    }
                    return;
                }
            }
            if (first) {
                if (this.follow) this.follow.pinTo(cellId, first);
                views.select(cellId, first);
                this.lastInspected = null;
                this.helpOpened();
                this.openInspector("read");
            } else {
                this.openInspector();
            }
        }

        paintInspectorButton() {
            if (!this.inspectorButton) return;
            this.inspectorButton.classList.toggle("is-on", Boolean(this.inspectorOpen));
            this.inspectorButton.setAttribute("aria-pressed", String(Boolean(this.inspectorOpen)));
        }

        paintSaved() {
            if (!this.savedNode) return;
            this.savedNode.innerHTML = "";
            this.savedNode.classList.toggle("is-failed", this.saveState === "failed");
            if (this.stale) this.savedNode.append("Updating…");
            else if (this.saveState === "saving") this.savedNode.append("Saving…");
            else if (this.saveState === "failed") this.savedNode.append("Not saved");
            else this.savedNode.append(icon("check", "xs"), "Saved");
        }

        paintSidebar() {
            const side = this.sidebar;
            // Built aside first: a repaint that draws the same sidebar (every poll while a step runs) leaves it
            // alone, so its list is never rebuilt and its scrollbar never flashes (owner 2026-12-16).
            const was = this.searchInput;
            const next = side.cloneNode(false);
            this.buildSidebar(next);
            if (next.className === side.className && next.innerHTML === side.innerHTML) {
                this.searchInput = was;
                return;
            }
            // A repaint keeps the list where it was scrolled to, set before the browser paints it.
            const scroller = side.querySelector(".sm-wf-list, .sm-tools");
            const kept = scroller ? scroller.scrollTop : null;
            side.className = next.className;
            side.replaceChildren(...next.childNodes);
            const again = kept ? side.querySelector(".sm-wf-list, .sm-tools") : null;
            if (again && again.scrollTop !== kept) again.scrollTop = kept;
        }

        buildSidebar(side) {
            side.classList.toggle("is-collapsed", this.collapsed);
            const avail = this.view.availability;
            const Flow = window.ScimapWorkflow;
            // Guided and not finished: the numbered steps are the sidebar.
            const guided = Flow && Flow.active(this);
            side.classList.toggle("is-guided", Boolean(guided));
            if (this.collapsed) {
                side.append(h("button.sm-rail-btn.is-toggle", { type: "button", "aria-label": guided ? "Show the steps" : "Show the tool list",
                    title: guided ? "Show the steps" : "Show the tool list", onclick: () => this.toggleSidebar() }, icon("panelOpen")));
                if (guided) {
                    Flow.rail(this, side);
                    return;
                }
                this.catalog.filter((cat) => !cat.library).forEach((cat, ci) => {
                    if (ci) side.append(h("span.sm-rail-rule"));
                    cat.tools.filter(listedTool).forEach((t) => {
                        const a = avail[t.id] || {};
                        side.append(h("button.sm-rail-btn", { type: "button", "aria-label": t.name, "data-guide": "tool:" + t.id,
                            title: t.name + (a.reason ? " — " + a.reason : ""), "aria-disabled": String(!a.enabled),
                            onclick: () => this.pickTool(t.id) }, icon(t.icon)));
                    });
                });
                // The library: one button at the foot of the rail, in place of a row per analysis.
                if (this.hasLibrary()) {
                    side.append(h("span.sm-rail-fill"), h("button.sm-rail-btn.sm-rail-lib", { type: "button",
                        "aria-label": "Advanced analysis", title: "Advanced analysis", "data-guide": "library",
                        onclick: () => this.openLibrary() }, icon("library")));
                }
                return;
            }
            if (guided) {
                Flow.sidebar(this, side);
                return;
            }
            const searchInput = h("input", { type: "search", placeholder: "Search tools", "aria-label": "Search tools",
                value: this.search });
            searchInput.addEventListener("input", () => { this.search = searchInput.value; this.paintToolList(list); });
            searchInput.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    const first = list.querySelector('.sm-tool:not([aria-disabled="true"])');
                    if (first) first.click();
                } else if (e.key === "Escape") {
                    searchInput.value = "";
                    this.search = "";
                    this.paintToolList(list);
                    searchInput.blur();
                }
            });
            this.searchInput = searchInput;
            const list = h("div.sm-tools");
            // A guided analysis that is finished folds its steps above the tools.
            const done = Flow && Flow.guiding(this) ? Flow.folded(this) : null;
            side.append(
                h("div.sm-side-head", null, h("span.sm-side-title", null, "Analysis tools"),
                    this.compass("notebook"),
                    iconButton("panelClose", "Collapse the tool list", () => this.toggleSidebar())),
                // Element.append writes a null as the text "null": only a node.
                ...(done ? [done] : []),
                h("label.sm-search", null, icon("search"), searchInput),
                list,
                // Custom analysis: the way back to Guided, where Guided keeps "Switch to Custom analysis" (owner,
                // 2026-12-11).
                h("div.sm-side-foot.sm-wf-foot", null,
                    ...((this.view.workflow || {}).mode === "custom" && Flow
                        ? [h("button.sm-wf-switch", { type: "button", onclick: () => Flow.chooseMode(this, "guided") },
                            icon("swap", "sm"), h("span", null, "Switch to Guided analysis"))] : []),
                    h("div.sm-brand", null, h("span.sm-brand-by", null, "Powered by"), window.ScimapIcons.mark(),
                        h("span.sm-brand-name", null, "SCIMAP Pro"))));
            this.paintToolList(list);
        }

        /** The guide icon of a tool, a sheet or the notebook, or null when no video covers it. */
        compass(name, options) {
            return window.ScimapGuide ? window.ScimapGuide.compass(this, name, options) : null;
        }

        /** Whether any tool lives in the Advanced analysis library (tools.CARDS). */
        hasLibrary() {
            return Object.values(this.tools || {}).some((t) => t && t.card && !t.retired);
        }

        openLibrary() {
            if (window.ScimapAnalysisLibrary) window.ScimapAnalysisLibrary.open(this);
        }

        // A row is its name only (owner, 2026-12-05: no reasons under rows). A
        // blocked row is dimmed; its reason and the step that unlocks it ("Add
        // Normalize") are its tooltip, and a click takes that step, or says
        // the reason on the row when there is none. Tools this data is not for
        // fold at the foot.
        rowTitle(t, a) {
            if (a.enabled || !a.reason) return t.summary;
            return a.reason + (a.fix && a.fix.action ? ". Click: " + a.fix.label : "");
        }

        /** A row's hover text. A blocked row's reason is the only place it is said, so it is the fast tooltip
         *  (tooltip.js), up at once; the browser's own takes a second, and a row passed over says nothing.
         *  An open row's summary stays the plain title. */
        rowTip(t, a) {
            const text = this.rowTitle(t, a);
            return !a.enabled && a.reason ? { "data-tooltip": text } : { title: text };
        }

        paintToolList(list) {
            list.innerHTML = "";
            const q = this.search.trim().toLowerCase();
            const avail = this.view.availability;
            // Every word typed, whatever its ending ("Neighborhoods" finds Neighborhood detection); by name or
            // summary first, else by the words a tool is also known by ("niche").
            const typed = q.split(/[^\p{L}\p{N}]+/u).filter(Boolean).map((w) => (w.length > 5 ? w.replace(/(ations?|ings?|ies|ion|ed|es|s|e)$/, "") : w));
            const within = (text) => typed.every((w) => text.includes(w));
            const said = (t) => (t.name + " " + (t.summary || "")).toLowerCase();
            const direct = !q || this.catalog.some((cat) => cat.tools.some((t) => said(t).includes(q) || within(said(t))));
            const matches = (t) => !q || said(t).includes(q) || within(said(t)) || (!direct && within(said(t) + " " + (t.find || "")));
            const folded = [];
            const listed = new Set();
            this.catalog.forEach((cat) => {
                // A library category (Advanced analysis) lives behind the link at the foot; a search finds its tools.
                if (cat.library && !q) {
                    cat.tools.forEach((t) => listed.add(t.id));
                    return;
                }
                const all = cat.tools.filter(listedTool).filter(matches);
                all.forEach((t) => listed.add(t.id));
                all.filter((t) => (avail[t.id] || {}).not_for).forEach((t) => folded.push(t));
                const tools = all.filter((t) => !(avail[t.id] || {}).not_for);
                if (!tools.length) return;
                list.append(h("div.sm-tools-group", null, cat.title));
                tools.forEach((t) => {
                    const a = avail[t.id] || {};
                    const tail = [];
                    if (t.id === "prepare" && a.done) tail.push(h("span.sm-tool-tail.is-done", { title: "Done" }, icon("check", "sm")));
                    if (t.id === "prepare" && a.start) tail.push(h("span.sm-tag", null, "Start here"));
                    if (t.viewer) tail.push(h("span.sm-tool-tail", null, "Viewer", icon("external", "xs")));
                    const row = h("button.sm-tool" + (t.id === "prepare" && a.start ? ".is-start" : ""), Object.assign({
                        type: "button", "aria-disabled": String(!a.enabled), "data-guide": "tool:" + t.id,
                        "data-tool": t.id, onclick: () => this.pickTool(t.id),
                    }, this.rowTip(t, a)), icon(t.icon),
                    h("span.sm-tool-text", null, h("span.sm-tool-name", null, t.name)),
                    tail);
                    const guide = this.compass(t.id);
                    list.append(guide ? h("div.sm-tool-row", null, row, guide) : row);
                    const notice = this.rowNotices && this.rowNotices[t.id];
                    if (notice) list.append(this.noticeNode(notice, () => { delete this.rowNotices[t.id]; this.paintToolList(list); }));
                });
            });
            // Tools SCIMAP Pro left out for this data are not hidden: they fold here, with the reason.
            Object.keys(avail).forEach((id) => {
                const a = avail[id] || {};
                const t = this.tools[id];
                // A library tool's card says it in the library; the list leaves it to a search there.
                if (a.hidden && a.not_for && t && !listed.has(id) && !HELPER_TOOLS.has(id) && !t.viewer && matches(t)
                    && (q || !t.card)) folded.push(t);
            });
            if (folded.length) {
                const open = Boolean(this.foldOpen);
                const body = h("div.sm-tools-fold-body", { hidden: !open }, folded.map((t) => {
                    const off = (avail[t.id] || {}).not_for || {};
                    // Still usable when the server allows it (PCA on imaging); only the reason sits first.
                    const usable = (avail[t.id] || {}).enabled;
                    const instead = !usable && off.instead && this.tools[off.instead] && (avail[off.instead] || {}).enabled ? off.instead : null;
                    // Name only; the reason, and the tool to use instead, are the tooltip.
                    const title = (off.reason || "") + (instead ? ". Use " + this.tools[instead].name + " instead" : "");
                    return h((usable ? "button" : "div") + ".sm-tool.is-not-for", Object.assign({ "data-tool": t.id, "data-tooltip": title },
                        usable ? { type: "button", onclick: () => this.pickTool(t.id) } : {}), icon(t.icon),
                        h("span.sm-tool-text", null, h("span.sm-tool-name", null, t.name)));
                }));
                const toggle = h("button.sm-tools-fold", { type: "button", "aria-expanded": String(open),
                    onclick: () => {
                        this.foldOpen = !this.foldOpen;
                        body.hidden = !this.foldOpen;
                        toggle.setAttribute("aria-expanded", String(this.foldOpen));
                    } }, icon("chevR", "xs"), h("span", null, "Not for this data"), h("span.sm-more-count", null, String(folded.length)));
                list.append(toggle, body);
            }
            if (!list.children.length) list.append(h("div.sm-tools-group", null, "No tool matches “" + this.search + "”"));
            // The analyses used less often: a quiet link at the end of the list (not pinned to the foot, where it
            // would take the list's room: owner, 2026-12-12) opens their library (scimapAnalysisLibrary.js). A
            // search lists them as rows instead.
            if (!q && this.hasLibrary()) {
                list.append(h("button.sm-lib-link", { type: "button", "data-guide": "library", "aria-haspopup": "dialog",
                    onclick: () => this.openLibrary() }, icon("library", "xs"), h("span", null, "Advanced analysis"),
                icon("arrowR", "xs")));
            }
        }

        /** A blocked row's way forward (server notebooks._offer_fixes). */
        applyFix(fix, toolId) {
            if (!fix || !fix.action) return;
            // The tool asked for comes back once the samples have their groups (closeSetup).
            if (fix.action === "samples") { this.openSetup("samples").then(() => { this.wantedTool = toolId || null; }); return; }
            this.sayFirst(fix, toolId);
            if (fix.action === "go" && fix.cell) {
                this.select(fix.cell);
                this.focusCell(fix.cell, true);
                return;
            }
            // "Add anyway" adds Compare groups as a description (owner D14): its params say so.
            if (fix.action === "add" && fix.tool) this.addTool(fix.tool, fix.params || {});
        }

        /** A click on a blocked tool opened another step: which, and why ("Cell–cell interaction needs cell labels. Run
         *  Clustering first."). */
        sayFirst(fix, toolId) {
            const wanted = this.tools[toolId];
            const why = /^Requires /.test((this.view.availability[toolId] || {}).reason || "")
                && this.view.availability[toolId].reason.replace(/^Requires /, "needs ").replace(/\.$/, "");
            const cell = fix.cell && this.view.notebook.cells.find((c) => c.id === fix.cell);
            const first = this.tools[cell ? cell.tool : fix.tool];
            if (wanted && why && first && first.id !== toolId) this.toast(wanted.name + " " + why + ". Run " + first.name + " first.");
        }

        /** C8: a refusal that stays where it happened until dismissed or fixed (role alert). */
        noticeNode(err, dismiss, more) {
            const E = window.ScimapError;
            const node = E.node(err, { ws: this, where: "step", onAct: dismiss,
                extra: (more || []).concat([button("Dismiss", { class: "sm-btn-sm", onclick: (e) => { e.stopPropagation(); dismiss(); } })]) });
            node.setAttribute("role", "alert");
            node.classList.add("sm-notice");
            return node;
        }

        toggleSidebar(options) {
            if (this.focus) this.focus.chose("side");
            this.collapsed = !this.collapsed;
            if (!(options && options.keep)) store(SIDEBAR_KEY, this.collapsed ? "collapsed" : "open");
            this.paintSidebar();
            // The rail animates its width (its contents fade in, only now: not on every repaint); reflow when settled.
            this.sidebar.classList.add("is-toggling");
            setTimeout(() => { this.sidebar.classList.remove("is-toggling"); this.reflow(); }, 220);
        }

        // A tool picked on the page. `opts.stage` false (an error's own fix)
        // adds a step that a later pick never replaces.
        pickTool(toolId, opts) {
            const a = this.view.availability[toolId] || {};
            if (toolId === "gating") {
                this.openViewer({ tool: "gating" });
                return;
            }
            // One Gate cells step holds every marker's gates: go to it.
            const gateStep = toolId === "gate" && this.view.notebook.cells.find((c) => c.tool === "gate");
            if (gateStep) {
                this.select(gateStep.id);
                this.focusCell(gateStep.id, true);
                return;
            }
            if (!a.enabled) {
                // The named way forward; never a second Prepare (UX-10). With
                // none, the reason stays on the row (C8), not in a toast.
                if (a.fix && a.fix.action) {
                    this.applyFix(a.fix, toolId);
                } else if (a.reason || (a.not_for && a.not_for.reason)) {
                    this.rowNotices = Object.assign({}, this.rowNotices, { [toolId]: { code: "precondition_missing",
                        title: this.tools[toolId] ? this.tools[toolId].name + " cannot run yet" : "", message: a.reason || a.not_for.reason } });
                    this.paintSidebar();
                }
                return;
            }
            if (toolId === "prepare") {
                const existing = this.view.notebook.cells.find((c) => c.tool === "prepare");
                if (existing) {
                    this.focusCell(existing.id, true);
                    return;
                }
            }
            const short = this.tools[toolId] && this.tools[toolId].opens;
            if (short) {
                const t = this.tools[toolId];
                this.addTool(t.opens, {}, null, { stage: true, views: [{ id: t.view, view: t.view, opts: {} }] });
                return;
            }
            this.addTool(toolId, {}, null, { stage: !(opts && opts.stage === false) });
        }

        paintColumn() {
            if (!this.column) return;
            const nb = this.view.notebook;
            const column = this.column;
            if (!this.titleRow) {
                this.titleInput = h("input.sm-title-input", { "aria-label": "Notebook title", value: nb.title, maxlength: "120", spellcheck: "false" });
                this.titleInput.addEventListener("change", () => this.op({ op: "set_title", title: this.titleInput.value }));
                this.titleInput.addEventListener("keydown", (e) => { if (e.key === "Enter") this.titleInput.blur(); });
                this.titleActions = h("div.sm-title-actions");
                this.titleRow = h("div.sm-titlebar", null,
                    h("div.sm-titlebar-text", null, this.titleInput), this.titleActions);
            }
            if (document.activeElement !== this.titleInput) this.titleInput.value = nb.title;
            const w = this.view.working || {};
            const folder = nb.results_dir || (w.results_dir || "");
            // Where its results are kept: on asking, not a line under every title.
            if (folder) this.titleInput.setAttribute("data-tooltip", "Results in " + tildePath(folder));
            else this.titleInput.removeAttribute("data-tooltip");
            this.titleActions.innerHTML = "";
            const runnable = nb.cells.some((c) => ["idle", "failed", "outdated", "cancelled"].includes(c.state));
            // Results an older Plexora made: one action runs them all again
            // (ARCHITECTURE-R5-06). It replaces Run all, which it includes.
            const unverified = nb.cells.some((c) => c.state === "done" && c.derived && c.derived.verified === false);
            if (unverified) {
                this.titleActions.append(button("Re-run the notebook", { kind: "quiet", icon: "playAll",
                    title: "Runs every step again, including those made by an older Plexora",
                    onclick: () => this.runAll(true) }));
            } else if (runnable && nb.cells.length > 1) {
                this.titleActions.append(button("Run all", { kind: "quiet", icon: "playAll", onclick: () => this.runAll() }));
            }
            if (nb.cells.length > 1) {
                const allCollapsed = [...nb.cells, ...(nb.summaries || []).filter((s) => !s.removed)].every((c) => c.collapsed);
                this.titleActions.append(button(allCollapsed ? "Expand all" : "Collapse all", { kind: "quiet",
                    onclick: () => this.op({ op: "set_collapsed", collapsed: !allCollapsed }) }));
            }
            if (!column.contains(this.titleRow)) column.prepend(this.titleRow);
            // C8: a refusal with no step to sit on stays under the title until dismissed.
            if (this.pageNoticeNode) this.pageNoticeNode.remove();
            this.pageNoticeNode = this.pageNotice ? this.noticeNode(this.pageNotice, () => { this.pageNotice = null; this.paintColumn(); }) : null;

            // A note above a lone Prepare step, as the design draws it.
            const prepare = nb.cells.find((c) => c.tool === "prepare");
            const onlyPrepare = nb.cells.length === 1 && prepare && prepare.state !== "done";
            this.paintIntro(onlyPrepare);

            const wanted = new Set(nb.cells.map((c) => c.id));
            for (const [id, node] of this.cellNodes) {
                if (!wanted.has(id)) {
                    if (node.smAfter) node.smAfter.remove();
                    node.remove();
                    this.cellNodes.delete(id);
                    this.signatures.delete(id);
                    this.stopTicker(id);
                }
            }
            let anchor = this.titleRow;
            if (this.pageNoticeNode) {
                anchor.after(this.pageNoticeNode);
                anchor = this.pageNoticeNode;
            }
            // The guided Next is said once: under the last step that has one. Earlier steps' Next blocks
            // (a folded Prepare's, say) point at the same next step and were a second copy of it.
            const guidedNext = (cell) => {
                const n = this.cellNodes.get(cell.id);
                return Boolean(n && n.smAfter && n.smAfter.querySelector(".sm-wf-nextblock"));
            };
            let lastNextId = null;
            // A route stage's lasting card (Name the cell types): at its place in the guide's order, drawn again
            // only when what it says changes.
            const Flow = window.ScimapWorkflow;
            const cards = Flow && Flow.stageCards ? Flow.stageCards(this) : [];
            if (!this.stageCardNodes) this.stageCardNodes = new Map();
            this.stageCardNodes.forEach((v, id) => {
                if (!cards.some((c) => c.id === id)) { v.node.remove(); this.stageCardNodes.delete(id); }
            });
            const cardNode = (c) => {
                let v = this.stageCardNodes.get(c.id);
                if (!v || v.key !== c.key) {
                    const node = Flow.stageCard(this, c.id);
                    if (v) v.node.remove();
                    if (!node) { this.stageCardNodes.delete(c.id); return null; }
                    v = { key: c.key, node };
                    this.stageCardNodes.set(c.id, v);
                }
                return v.node;
            };
            const placeCard = (c) => {
                const node = cardNode(c);
                if (!node) return;
                if (anchor.nextSibling !== node) anchor.after(node);
                anchor = node;
            };
            // What was said stands between the steps, and a run of checks folds into one line (scimapAssistant.js).
            const talk = this.assistant || null;
            if (talk) {
                talk.begin();
                anchor = talk.place("", anchor);
            }
            nb.cells.forEach((cell) => {
                cards.filter((c) => c.before === cell.id).forEach(placeCard);
                if (talk) anchor = talk.before(cell, anchor);
                const signature = this.signature(cell);
                // v1-edit came or went (a merge, its undo, History's switch): the step's result and plots are
                // another column's now, under the same run (owner 2026-12-16).
                const edit = this.editKey(cell.id);
                if (!this.editKeys) this.editKeys = new Map();
                if (this.editKeys.has(cell.id) && this.editKeys.get(cell.id) !== edit) this.forgetResults(cell.id);
                this.editKeys.set(cell.id, edit);
                let node = this.cellNodes.get(cell.id);
                if (!node || this.signatures.get(cell.id) !== signature) {
                    const fresh = this.renderCell(cell);
                    if (!node && this.painted) fresh.classList.add("is-new");
                    // The assistant's step came back with its result: what is new in it fades in.
                    if (node && talk && talk.running && cell.state === "done" && node.classList.contains("is-running-now")) fresh.classList.add("is-back");
                    if (node && node.classList.contains("is-running-now") && cell.state === "done" && this.follow && !(talk && talk.running)) this.follow.ranHere(cell.id);
                    fresh.classList.toggle("is-running-now", cell.state === "running" || cell.state === "queued");
                    // A fold, an unfold, Settings or History opening: the step
                    // slides from its old height to its new one.
                    const from = node && this.sliding.has(cell.id) ? node.getBoundingClientRect().height : null;
                    this.sliding.delete(cell.id);
                    // While the assistant works, a step grows or shrinks to its new height instead of jumping to it.
                    const ease = node && from === null && talk && talk.chasing ? node.getBoundingClientRect().height : 0;
                    if (node && node.smAfter) node.smAfter.remove();
                    if (node) node.replaceWith(fresh);
                    if (ease) talk.easeStep(fresh, ease);
                    if (from !== null) window.ScimapDom.slide(fresh, from);
                    node = fresh;
                    this.cellNodes.set(cell.id, node);
                    this.signatures.set(cell.id, signature);
                }
                if (anchor.nextSibling !== node) anchor.after(node);
                node.classList.toggle("is-selected", cell.id === this.selectedId);
                node.classList.toggle("is-tucked", Boolean(talk && talk.tucked(cell)));
                anchor = node;
                if (this.questions) anchor = this.questions.changesAfter(cell.id, anchor);
                if (talk) anchor = talk.place(cell.id, anchor);
                // What comes next stands under the step and what was said about it, outside its card.
                if (node.smAfter) {
                    // A step the conversation or the assistant went on from has had its next one.
                    node.smAfter.classList.toggle("is-tucked", node.classList.contains("is-tucked") || Boolean(talk && talk.running)
                        || Boolean(cell !== nb.cells[nb.cells.length - 1]
                            && ((cell.by && cell.by.kind === "assistant") || (talk && talk.follows(cell.id)))));
                    if (anchor.nextSibling !== node.smAfter) anchor.after(node.smAfter);
                    anchor = node.smAfter;
                }
                if (guidedNext(cell)) lastNextId = cell.id;
            });
            if (talk) talk.done();
            cards.filter((c) => !c.before).forEach(placeCard);
            nb.cells.forEach((cell) => {
                const n = this.cellNodes.get(cell.id);
                if (n && n.smAfter && guidedNext(cell)) n.smAfter.hidden = cell.id !== lastNextId;
            });
            this.paintEmpty(nb, anchor);
            this.paintFinal(anchor);
            this.painted = true;
            if (this.questions) this.questions.sync();
            if (this.follow) this.follow.sync();
        }

        // BEGINNER-13: a finished guided analysis ends on its summary card.
        paintFinal(anchor) {
            const Flow = window.ScimapWorkflow;
            const w = this.view.workflow || {};
            const key = JSON.stringify(w.final ? [w.final, w.found] : null);
            // Under the last step it sums up; a step added since stands below it, at the end of the page.
            const told = new Set((w.stages || []).filter((s) => s.status === "done").map((s) => (s.cells || [])[0]));
            const last = this.view.notebook.cells.filter((c) => told.has(c.id)).pop();
            const node = last && this.cellNodes.get(last.id);
            if (node && node.isConnected) anchor = node.smAfter && node.smAfter.isConnected ? node.smAfter : node;
            if (this.finalNode && this.finalKey === key) {
                if (anchor.nextSibling !== this.finalNode) anchor.after(this.finalNode);
                return;
            }
            if (this.finalNode) this.finalNode.remove();
            this.finalKey = key;
            this.finalNode = Flow && Flow.finalCard ? Flow.finalCard(this) : null;
            if (this.finalNode) anchor.after(this.finalNode);
        }

        paintIntro(show) {
            if (!show) {
                if (this.afterNode) this.afterNode.remove();
                return;
            }
            // Prepare explains itself; only the "after this step" line is drawn.
            if (!this.afterNode) {
                this.afterNode = h("div.sm-after", null, icon("chevR", "sm"),
                    "Next: clustering, UMAP, summaries and spatial tools.");
            }
        }

        paintEmpty(nb, anchor) {
            // In a guided analysis the Next block under Prepare leads; the start cards would compete with it.
            const guided = window.ScimapWorkflow && window.ScimapWorkflow.active(this);
            // Once a conversation is under way, what it adds comes here instead.
            const talking = this.assistant && this.assistant.talk && this.assistant.talk.turns.length > 0;
            const showEmpty = !guided && !talking && (nb.cells.length === 0 || (nb.cells.length === 1 && nb.cells[0].tool === "prepare" && nb.cells[0].state === "done"));
            if (this.afterNode) {
                const only = nb.cells.length === 1 && nb.cells[0].tool === "prepare" && nb.cells[0].state !== "done";
                if (only) anchor.after(this.afterNode);
                else this.afterNode.remove();
            }
            if (!showEmpty) {
                if (this.emptyNode) this.emptyNode.remove();
                return;
            }
            const a = this.view.availability;
            const card = (id, iconName, title, text) => h("button", { type: "button", disabled: !(a[id] && a[id].enabled) || null, "data-guide": "suggest:" + id,
                title: a[id] && a[id].reason ? a[id].reason : null, onclick: () => this.addTool(id, {}, null, { stage: true }) },
            h("strong", null, icon(iconName), title), h("span", null, text));
            const w = this.view.working;
            const starters = this.assistant && this.assistant.starters ? this.assistant.starters() : [];
            const empty = h("div.sm-empty", null,
                h("div", null, h("h2", null, "Start an analysis"),
                    h("p", null, "Pick a tool on the left to add a step. Nothing runs until you press Run; each step keeps its settings.")),
                starters.length ? h("div.sm-starters", null, h("span", null, "Or ask a question"),
                    starters.map((q) => h("button", { type: "button", onclick: () => this.assistant.ask(q) }, q))) : null,
                // UX-11: the cards follow the data kind (modes.start_cards: ST starts on Normalize).
                h("div.sm-suggest", null, (this.view.start || []).map((s) => card(s.id, s.icon, s.title, s.text))),
                window.ScimapGuide ? window.ScimapGuide.offerRow(this) : null,
                w && w.exists ? h("div.sm-after", { style: { padding: 0 } }, icon("check", "sm"),
                    "Data is ready: " + n(w.n_cells) + " cells and " + (w.markers || []).length + ((w.markers || []).length === 1 ? " marker in " : " markers in ") + w.file + ".") : null);
            if (this.emptyNode) this.emptyNode.replaceWith(empty);
            else anchor.after(empty);
            this.emptyNode = empty;
        }

        signature(cell) {
            const job = cell.job || {};
            return JSON.stringify([cell.state, cell.live || null, cell.collapsed, cell.run && cell.run.run_id, cell.run && cell.run.status,
                cell.stale, job.status, job.stage, job.ahead, cell.chips, cell.choices,
                // Compare groups' Confirm: the strip goes and Run comes on without a reload.
                cell.confirm ? cell.confirm.text || true : null,
                // Check quality's flags ignored: its own bar and the "Includes N flagged cells" notes after it.
                cell.flags_ignored || null, cell.scope_note ? cell.scope_note.text : null,
                // Check quality's QC review: its card says where the review stands (a draft, applied, the counts).
                cell.review_status || null,
                // A spatial step's "No pixel size" note: it goes as soon as the size is set.
                cell.pixel_ask || null, cell.unplaced || null,
                this.view.working && this.view.working.mtime, this.view.notebook.cells.length,
                this.locals.get(cell.id) && this.locals.get(cell.id).version,
                cell.tool === "celltypes" ? [cell.params.rules, cell.params.states, cell.params.engine, cell.gated] : null, cell.params.source,
                Cells().shownRun(cell) ? null : cell.params.method, cell.params.graph,
                cell.tool === "function" ? cell.params.function : null, cell.by ? cell.by.kind : null,
                cell.tool === "prepare" ? [cell.params, this.view.notebook.results_dir, this.view.notebook.context,
                    this.view.notebook.memory, (this.view.working || {}).reading] : null, cell.version, cell.versions,
                this.workflowKey(), cell.edit ? [cell.edit.shown, cell.edit.column, cell.edit.chip] : null]);
        }

        // What a guided step's footer reads: the mode and each stage's status.
        workflowKey() {
            const wf = this.view.workflow || {};
            if (wf.mode !== "guided") return wf.mode || "";
            return wf.status + "|" + (wf.ready ? "ready" : "") + "|" + (wf.images_missing || []).join("/") + "|" +
                (wf.stages || []).map((s) => s.id + ":" + s.status + (s.check ? ":" + s.check.text : "") +
                    (s.choose ? ":" + s.choose.chosen : "") + (s.found ? ":" + s.found.text : "") +
                    ":" + (s.cells || []).join(".")).join(",");
        }

        renderCell(cell) {
            this.stopTicker(cell.id);
            try {
                return Cells().render(cell, this.ctx());
            } catch (err) {
                console.error(err); // eslint-disable-line no-console
                return h("section.sm-cell", { "data-cell": cell.id }, h("div.sm-cell-head", null,
                    h("span.sm-cell-sub", null, "This step could not be drawn: " + err.message), h("span.sm-spacer"),
                    Cells().deleteButton(cell, this.ctx())));
            }
        }

        rerender(cellId, animate) {
            if (this.setupOpen) {
                if (this.setupView) this.setupView.load().then(() => this.setupView.paint()).catch(() => null);
                return;
            }
            const local = this.local(cellId);
            local.version = (local.version || 0) + 1;
            if (animate) this.sliding.add(cellId);
            this.paintColumn();
        }

        focusCell(cellId, flash) {
            const node = this.cellNodes.get(cellId);
            if (!node) return;
            node.scrollIntoView({ behavior: "smooth", block: "nearest" });
            if (flash) {
                node.classList.add("is-flash");
                setTimeout(() => node.classList.remove("is-flash"), 900);
            }
        }

        // -- the context steps render with ------------------------------------

        ctx() {
            const self = this;
            const Flow = window.ScimapWorkflow;
            return {
                // The page itself, for what routes a refusal's action (scimapError.js).
                ws: this,
                nb: this.view.notebook,
                view: this.view,
                work: this.view.working || {},
                status: this.status,
                tools: this.tools,
                // The guided analysis: a tool that opens later, a step's footer, its intro again.
                locked: (tool) => Boolean(Flow && Flow.locked(this, tool)),
                guidedActive: () => Boolean(Flow && Flow.active(this)),
                stepFoot: (cell) => (Flow ? Flow.stepFoot(this, cell) : null),
                stepInfo: (cell) => (Flow && Flow.stepInfo ? Flow.stepInfo(this, cell) : null),
                nextLine: (cell) => (Flow && Flow.nextLine ? Flow.nextLine(this, cell) : null),
                aboutStep: (cell) => (Flow ? Flow.about(this, cell) : null),
                guideButton: (compact) => (window.ScimapGuide ? window.ScimapGuide.footButton(this, compact) : null),
                index: (id) => this.view.notebook.cells.findIndex((c) => c.id === id) + 1,
                local: (id) => this.local(id),
                rerender: (id, animate) => this.rerender(id, animate),
                op: (op, o) => this.op(op, o),
                setParams: (id, params, immediate, auto) => this.setParams(id, params, immediate, auto),
                setDraft: (id, text) => {
                    const node = this.cellNodes.get(id);
                    const pill = node && node.querySelector(".sm-cell-head .sm-state");
                    if (pill) pill.textContent = "Draft · " + text;
                    this.local(id).draft = "Draft · " + text;
                },
                run: (id, body) => this.run(id, body),
                cancel: (id) => this.cancel(id),
                addTool: (tool, params, after, opts) => this.addTool(tool, params, after, opts),
                result: (id, runId) => this.result(id, runId),
                colors: (id, column) => API.colors(this.notebookId, id, column).then((a) => a.colors),
                helpOpened: () => this.helpOpened(),
                stability: (id, compute) => API.stability(this.notebookId, id, compute).then((a) => a.stability),
                // A step's result fetched and drawn again (the neighborhoods table after a stability check).
                refreshResult: (id) => {
                    const cell = this.view.notebook.cells.find((c) => c.id === id);
                    const run = cell && Cells().shownRun(cell);
                    if (run) this.results.delete(id + ":" + run.run_id + ":" + this.editKey(id));
                    this.rerender(id);
                },
                noticed: (id) => (this.noticed ? (this.noticed.steps[id] || []).map((d) => this.noticed.doubts.get(d)).filter(Boolean) : []),
                figures: (id, runId) => this.figures(id, runId),
                recolor: (id, column) => this.recolor(id, column),
                // The embedding's Color by: kept with the step (View in tissue
                // colours by it) without redrawing the step.
                setColor: (id, column) => {
                    const cell = this.view.notebook.cells.find((c) => c.id === id);
                    if (cell) cell.params = Object.assign({}, cell.params, { color: column });
                    return this.op({ op: "set_display", id, display: { color: column } }, { quiet: true });
                },
                openEmbedding: (id, handoff) => this.openEmbedding(id, handoff),
                refreshView: () => this.loadView().catch(() => null),
                figureMenu: (anchor, cell, entry) => this.figureMenu(anchor, cell, entry),
                figureFile: (cell, entry, fmt) => this.figureFile(cell, entry, fmt),
                drawView: (id, view, opts, compute) => API.drawView(this.notebookId, id, view, opts, compute).then((a) => a.figure),
                inspect: (id, panelId, section) => this.inspect(id, panelId, section),
                readHelp: (id) => this.readHelp(id),
                keepOutlines: (id, leaveOut) => window.ScimapRegions.keepOutlines(this, id, leaveOut),
                closeInspector: () => this.closeInspector(),
                reflow: () => this.reflow(),
                selectedId: () => this.selectedId,
                // Gone to by name (Found so far, Needs attention, a source): it opens, a folded row shows nothing.
                goStep: async (id) => {
                    const cell = this.view.notebook.cells.find((c) => c.id === id);
                    if (cell && cell.collapsed) await this.op({ op: "set_collapsed", id, collapsed: false });
                    if (this.follow) { this.follow.goTo(id); return; }
                    this.select(id);
                    this.focusCell(id, true);
                },
                // The sidebar's Open step: a folded step unfolds and draws its plots, which the sidebar then shows.
                openStep: (id) => {
                    const cell = this.view.notebook.cells.find((c) => c.id === id);
                    if (cell && cell.collapsed) this.op({ op: "set_collapsed", id, collapsed: false });
                },
                // The sidebar's summary: the top bar's data picker, letting go of a pin, its Next.
                dataEntry: () => this.dataEntry(),
                pickData: (anchor) => this.pickData(anchor),
                dataType: () => (this.view && this.view.data_type) || {},
                dataTip: () => (this.dataPickerStep() ? "The data the selected step works on" : "The data new steps start on"),
                unpin: () => this.follow && this.follow.unpin(),
                // Hypotheses the data settled, for Found so far (scimapQuestions.js).
                claims: () => (this.questions ? this.questions.found() : []),
                // Beside Research and the Map: what moved, in place of the plot's settings.
                // Each row with what it is (an idea, a decision, or the word a hypothesis came to), from the change it
                // was made of: the rows stand in the order of `moved`.
                moved: () => {
                    const q = this.questions;
                    if (!q || !["research", "map"].includes(q.mode)) return null;
                    const what = { idea: { word: "Idea" }, decision: { word: "Decision" }, lesson: { word: "Lesson" } };
                    return q.changedRows().map((row, i) => {
                        const c = (q.moved || [])[i] || {};
                        return Object.assign({ mark: c.kind === "word" ? { word: c.now.page, tone: c.now.page_tone } : what[c.kind] || null }, row);
                    });
                },
                goNext: (next) => {
                    if (next.kind === "stage" && Flow) Flow.open(this, next.id);
                    else if (next.kind === "tool") this.addTool(next.tool, next.params || {}, next.after);
                    else if (next.kind === "start") this.addTool(next.tool, {}, null, { stage: true });
                },
                runAll: () => this.runAll(),
                exportNotebook: () => this.exportDialog(),
                saveData: () => this.saveDataDialog(),
                notebook: () => this.view && this.view.notebook,
                working: () => (this.view && this.view.working) || {},
                closeFloating: () => this.closeFloating(),
                lasso: (id, polygon, color) => API.lasso(this.notebookId, id, polygon, color).then((a) => a.selection),
                column: (name, cellId) => this.columnSummary(name, cellId),
                plan: (folder) => API.plan(this.notebookId, folder).then((a) => a.plan),
                viewInViewer: (id, body) => this.viewInViewer(id, body),
                viewColumn: (column, focus) => this.viewColumn(column, focus),
                menu: (anchor, items) => this.menu(anchor, items),
                toast: (text, action) => this.toast(text, action),
                refusal: (err, where) => this.refusal(err, where),
                colorOf: (column) => this.colorOf(column),
                nameOf: (column, data) => this.nameOf(column, data),
                defaultLabel: (cell) => this.defaultLabel(cell),
                chooseMarkers: (anchor, all, chosen, done, onClose) => this.chooseMarkers(anchor, all, chosen, done, onClose),
                browseFolder: (id, start) => this.browseFolder(id, start),
                setResultsDir: (id, path) => this.setResultsDir(id, path),
                deleteStep: (id) => this.deleteStep(id),
                sendToFigure: (anchor, cell, entry) => this.sendToFigure(anchor, cell, entry),
                csvFor: (cell) => this.csvFor(cell),
                openLicence: () => this.licenceDialog(),
                startTrial: () => this.startTrial(),
                openSetup: (step) => this.openSetup(step),
                focusPrepare: () => {
                    const p = this.view.notebook.cells.find((c) => c.tool === "prepare");
                    if (p) this.focusCell(p.id, true);
                },
                stamp: () => this.recordsStamp,
                adopt: (view) => this.apply(view),
                popover: (anchor, node) => {
                    this.closeFloating();
                    this.place(node, anchor);
                    return () => this.closeFloating();
                },
                viewerUrl: (project) => this.viewerHref(project),
                makeCurrent: async (id, version, confirm) => {
                    await this.flush();
                    let answer;
                    try {
                        answer = await API.makeCurrent(this.notebookId, id, version, confirm);
                    } catch (err) {
                        // Another notebook on this file changed the result since (ADVQA-R4-05).
                        if (!(err.detail && err.detail.reason === "shared")) throw err;
                        this.dialog((close) => [
                            h("div.sm-dialog-head", null, h("div", null, h("h1", null, "Make v" + version + " current?"))),
                            h("div.sm-dialog-body", null, h("p", null, err.message)),
                            h("div.sm-dialog-foot", null, button("Cancel", { onclick: close }),
                                button("Make current", { kind: "warn", onclick: () => { close(); self.ctx().makeCurrent(id, version, true); } })),
                        ], { alert: true, width: 460 });
                        return;
                    }
                    this.forgetResults(id);
                    this.apply(answer.view);
                    this.rerender(id);
                },
                ownCopy: () => this.ownCopy(),
                restoreImported: async (id) => {
                    try {
                        const answer = await API.restoreImported(this.notebookId, id);
                        this.forgetResults(id);
                        this.apply(answer.view);
                        this.rerender(id);
                    } catch (err) {
                        this.refusal(err, { cell: id });
                    }
                },
                ticker: (id, fn) => {
                    self.stopTicker(id);
                    self.tickers.set(id, setInterval(fn, 1000));
                },
            };
        }

        local(id) {
            if (!this.locals.has(id)) this.locals.set(id, {});
            return this.locals.get(id);
        }

        stopTicker(id) {
            const t = this.tickers.get(id);
            if (t) clearInterval(t);
            this.tickers.delete(id);
        }

        // A category's colour as SCIMAP Pro's figures draw it (server palette.py).
        colorOf(column) {
            const info = ((this.view.working || {}).columns || []).find((c) => c.name === column);
            const colors = (info && info.colors) || {};
            const cats = info && info.categories ? info.categories : null;
            return (category, index) => {
                if (colors[String(category)]) return colors[String(category)];
                const i = cats ? cats.indexOf(String(category)) : -1;
                return window.ScimapPlots.color(i >= 0 ? i : index);
            };
        }

        // A cluster's suggested name (tl.nameClusters), as Clustering's result summary says it: one lookup per
        // column, read the same way by every legend and table (ScimapUi.names). `(category) => record or null`.
        nameOf(column, data) {
            const N = window.ScimapUi && window.ScimapUi.names;
            return N ? N.of(column, data) : () => null;
        }

        // The name a run will give its result when none is typed: the server's
        // own rule (tools.default_label), made unique among the data's columns
        // the same way (`_2`, `_3`), so the field can show it filled in.
        defaultLabel(cell) {
            // The server's own name for these settings (tools.auto_label), sent with each view.
            if (cell.default_label) return cell.default_label;
            const p = Object.assign({}, cell.params || {});
            const short = (v) => {
                const text = Number(v).toFixed(2).replace(/0+$/, "").replace(/\.$/, "");
                return text.indexOf(".") >= 0 ? text.replace(".", "p") : text;
            };
            const source = p.source || (cell.choice_defaults || {}).source || null;
            const own = ((cell.run || {}).effective || {}).label || null;
            if (cell.tool === "name_groups" && own) return own;
            let base;
            if (cell.tool === "cluster") {
                base = (p.method || "leiden") === "kmeans" ? "kmeans_k" + parseInt(p.k || 10, 10) : "leiden_r" + short(p.resolution || 0.6);
            } else if (cell.tool === "name_groups") {
                base = (source || "labels") + "_named";
            } else if (cell.tool === "markers") {
                base = source ? "markers_" + source : "rankFeatures";
            } else {
                base = { umap: "umap", celltypes: "celltypes", compare: "compareGroups", quality: "spatialOutlier",
                    normalize: "log", svg: "spatiallyVariableFeatures", distance: "spatialDistance",
                    interaction: "spatialCooccurrence", neighborhoods: "neighborhoods", region_enrichment: "roiEnrichment",
                    region_expression: "roiPseudobulkDE", association: "responseAssociation",
                    survival: "survivalAnalysis", proximity: "spatialProximityScore", aggregates: "spatialAggregate",
                    hotspots: "spatialHotspots", gradients: "spatialGradients", boundary: "boundaryAnalysis",
                    mixed_model: "mixedModel", fold_change: "foldChange" }[cell.tool]
                    || cell.tool;
            }
            const taken = new Set(((this.view.working || {}).columns || []).map((c) => c.name));
            if (own) taken.delete(own);
            let name = base;
            for (let i = 2; taken.has(name); i += 1) name = base + "_" + i;
            return name;
        }

        // Results are cached by run, so a version made current draws from its
        // own; this drops a step's cached ones all the same.
        forgetResults(cellId) {
            if (window.ScimapViews) window.ScimapViews.forget(cellId);
            for (const key of Array.from(this.results.keys())) if (key.indexOf(cellId + ":") === 0) this.results.delete(key);
            if (this.figureSets) for (const key of Array.from(this.figureSets.keys())) if (key.indexOf(cellId + ":") === 0) this.figureSets.delete(key);
        }

        /** The column a step's edited version (v1-edit) shows, or "": part of its result and figure keys. */
        editKey(cellId) {
            const cell = ((this.view && this.view.notebook && this.view.notebook.cells) || []).find((c) => c.id === cellId);
            return cell && cell.edit && cell.edit.shown ? String(cell.edit.column || "") : "";
        }

        async result(cellId, runId) {
            const key = cellId + ":" + runId + ":" + this.editKey(cellId);
            if (!this.results.has(key)) {
                this.results.set(key, API.result(this.notebookId, cellId).then((a) => {
                    const body = a.result;
                    // A Clustering result's names reach every place its column is shown before the next view does.
                    if (body && body.names && window.ScimapUi && window.ScimapUi.names) {
                        const cell = ((this.view && this.view.notebook && this.view.notebook.cells) || []).find((c) => c.id === cellId);
                        window.ScimapUi.names.take(body.column || body.label, body.names, (cell && cell.data_id) || "main");
                    }
                    return body;
                }));
                this.results.get(key).catch(() => this.results.delete(key));
            }
            return this.results.get(key);
        }

        displayKey(cellId) {
            const cell = this.view.notebook.cells.find((c) => c.id === cellId);
            if (!cell || cell.tool !== "umap") return "";
            const run = Cells().shownRun(cell) || {};
            return (cell.params && cell.params.color) || ((run.effective || {}).display || {}).color || "";
        }

        async figures(cellId, runId) {
            const key = cellId + ":" + runId + ":" + this.displayKey(cellId) + ":" + this.editKey(cellId);
            if (!this.figureSets) this.figureSets = new Map();
            if (!this.figureSets.has(key)) {
                this.figureSets.set(key, API.figures(this.notebookId, cellId).then((a) => a.figures));
                this.figureSets.get(key).catch(() => this.figureSets.delete(key));
            }
            return this.figureSets.get(key);
        }

        /** A person's colour for one group of `column` (a legend's picker): every map on the page takes it
         *  at once ("scimap:colors"), the notebook keeps it (palette.set_color), and the other steps are
         *  drawn again so their plots use it. `node`: the map it was picked on, whose step is not redrawn. */
        saveColor(column, category, color, node) {
            window.dispatchEvent(new CustomEvent("scimap:colors", { detail: { column, category, color } }));
            const source = node && node.closest ? node.closest("[data-cell]") : null;
            if (source) this.colorSource = source.dataset.cell;
            const key = column + "\u0000" + category;
            const known = this.pickedColors || (this.pickedColors = {});
            (known[column] || (known[column] = {}))[category] = String(color).toLowerCase();
            this.colorTimers = this.colorTimers || new Map();
            clearTimeout(this.colorTimers.get(key));
            // The picker's Custom field sends every step of a drag: keep the last.
            this.colorTimers.set(key, setTimeout(() => {
                this.colorTimers.delete(key);
                API.setColor(this.notebookId, column, category, color).then(() => {
                    clearTimeout(this.colorRedraw);
                    this.colorRedraw = setTimeout(() => this.redrawForColors(), 600);
                }).catch((err) => this.toast("The colour was not kept: " + err.message));
            }, 350));
        }

        /** What the assistant (or another window) changed in how results look: a step's plots, a UMAP's coloring,
         *  the colors of groups. The runs are the same, so nothing else would tell the page. */
        takeLooks() {
            const cells = (this.view.notebook && this.view.notebook.cells) || [];
            if (!this.umapColors) this.umapColors = new Map();
            cells.forEach((c) => {
                if (window.ScimapViews) window.ScimapViews.adopt(c);
                if (c.tool !== "umap") return;
                const color = (c.params && c.params.color) || "", was = this.umapColors.get(c.id);
                this.umapColors.set(c.id, color);
                if (was === undefined || was === color) return;
                const run = Cells().shownRun(c);
                if (run) this.results.delete(c.id + ":" + run.run_id + ":" + this.editKey(c.id));
                const local = this.local(c.id);
                local.version = (local.version || 0) + 1;
            });
            const picked = this.view.picked || {};
            if (!this.pickedColors) { this.pickedColors = JSON.parse(JSON.stringify(picked)); return; }
            if (this.colorTimers && this.colorTimers.size) return;
            let moved = false;
            Object.entries(picked).forEach(([column, groups]) => Object.entries(groups || {}).forEach(([category, color]) => {
                const known = this.pickedColors[column] || (this.pickedColors[column] = {});
                if (known[category] === color) return;
                known[category] = color;
                moved = true;
                window.dispatchEvent(new CustomEvent("scimap:colors", { detail: { column, category, color } }));
            }));
            if (moved) setTimeout(() => { if (!this.destroyed) this.redrawForColors(); }, 0);
        }

        redrawForColors() {
            if (this.colorTimers && this.colorTimers.size) return;
            if (this.figureSets) this.figureSets.clear();
            const cells = (this.view && this.view.notebook && this.view.notebook.cells) || [];
            cells.forEach((c) => {
                if (c.id === this.colorSource) return;
                // What was drawn and kept for it goes: its plots come back drawn with the new colours.
                if (window.ScimapViews) window.ScimapViews.forget(c.id);
                if (window.ScimapFigures) window.ScimapFigures.forget(c.id + ":");
                const local = this.local(c.id);
                local.version = (local.version || 0) + 1;
            });
            this.colorSource = null;
            this.paintColumn();
        }

        async recolor(cellId, column) {
            const cell = this.view.notebook.cells.find((c) => c.id === cellId);
            if (!cell) return;
            cell.params = Object.assign({}, cell.params, { color: column });
            if (this.umapColors) this.umapColors.set(cellId, column || "");
            const local = this.local(cellId);
            local.selection = null;
            await this.op({ op: "set_display", id: cellId, display: { color: column } }, { quiet: true });
            const run = Cells().shownRun(cell);
            if (run) this.results.delete(cellId + ":" + run.run_id + ":" + this.editKey(cellId));
            this.rerender(cellId);
        }

        // A figure for a paper: SCIMAP Pro draws it again through matplotlib.
        figureMenu(anchor, cell, entry) {
            const items = [{ label: entry.title + ", drawn by SCIMAP Pro", heading: true },
                { label: "PNG, 300 dpi", icon: "download", onSelect: () => this.figureFile(cell, entry, "png") },
                { label: "PDF", icon: "download", onSelect: () => this.figureFile(cell, entry, "pdf") },
                { label: "SVG", icon: "download", onSelect: () => this.figureFile(cell, entry, "svg") },
                { sep: true },
                { label: "Send to Figure Builder…", icon: "figure", onSelect: () => this.sendToFigure(anchor, cell, entry) }];
            this.menu(anchor, items);
        }

        async figureBlob(cell, entry, fmt) {
            await this.flush();
            const response = await fetch(API.figureUrl(this.notebookId, cell.id, entry.name, fmt, entry.view, entry.opts),
                { credentials: "same-origin" });
            if (!response.ok) {
                let message = "The figure could not be drawn.";
                try { message = (await response.json()).message || message; } catch (_) { /* not JSON */ }
                throw new Error(message);
            }
            const disposition = response.headers.get("Content-Disposition") || "";
            const match = /filename="([^"]+)"/.exec(disposition);
            return { blob: await response.blob(), name: match ? match[1] : entry.name + "." + fmt };
        }

        async figureFile(cell, entry, fmt) {
            this.toast("Drawing " + entry.title + " as " + fmt.toUpperCase() + "…");
            try {
                const { blob, name } = await this.figureBlob(cell, entry, fmt);
                window.ScimapPlots.download(name, blob);
            } catch (err) {
                this.refusal(err, { cell: cell.id });
            }
        }

        /** One label column's groups, read on the data the step works on
         *  (BEGINNER-R5-01: Name groups on a subset reads the subset's file). */
        async columnSummary(name, cellId) {
            const cell = cellId && this.view.notebook.cells.find((c) => c.id === cellId);
            const dataId = (cell && cell.data_id) || "main";
            const entry = (this.view.data || []).find((d) => d.id === dataId) || {};
            const stamp = (this.view.working || {}).mtime + "|" + dataId + "|" + (entry.mtime || entry.made_at || "");
            const key = name + ":" + stamp;
            if (!this.columns.has(key)) {
                this.columns.set(key, API.column(this.notebookId, name, cell ? cellId : null).then((a) => a.summary));
                this.columns.get(key).catch(() => this.columns.delete(key));
            }
            return this.columns.get(key);
        }

        // -- edits ---------------------------------------------------------------

        apply(view) {
            if (!view || this.destroyed) return;
            // The guided analysis finished while this page is open (Finish analysis; never a notebook opened
            // already finished, and never by itself when the last required step is done).
            const done = (v) => {
                const w = (v && v.workflow) || {};
                return w.mode === "guided" && w.status === "completed";
            };
            const finished = this.view && (this.view.notebook || {}).id === (view.notebook || {}).id
                && !done(this.view) && done(view);
            // A finished step stays on its result: the next stage opens only
            // when the person asks for it (OWNER-02).
            this.view = this.keepUnsaved(view);
            if (finished) setTimeout(() => this.analysisComplete(), 0);
            this.followDataCurrent();
            if (window.ScimapImagePick) window.ScimapImagePick.bind(this);
            if (this.setupOpen) {
                this.paintHeader();
                if (this.setupView) this.setupView.update();
                this.schedulePoll();
                return;
            }
            if (!this.sidebar) return;
            this.takeLooks();
            this.paintSidebar();
            this.paintColumn();
            this.paintOverview();
            this.paintHeader();
            // A running step's line takes its job's new snapshot in place.
            if (window.ScimapProgress) window.ScimapProgress.refresh(view);
            this.schedulePoll();
            this.lookOver();
        }

        /** What does not fit in the gates and cell types the steps rest on (server: secondlook.py), read once the page
         *  stands and again when a run finished: it reads the cells, so no result waits for it. */
        lookOver() {
            const nb = this.view && this.view.notebook;
            if (!nb || !nb.cells || this.stale || this.destroyed) return;
            if (nb.cells.some((c) => ["running", "queued"].includes(c.state))) return;
            const at = JSON.stringify([nb.settled_doubts ? Object.keys(nb.settled_doubts) : [],
                nb.cells.map((c) => [c.id, (Cells().shownRun(c) || {}).run_id || "", c.state])]);
            if (at === this.lookedAt) return;
            this.lookedAt = at;
            clearTimeout(this.lookTimer);
            this.lookTimer = setTimeout(async () => {
                let found;
                try { found = await API.noticed(this.notebookId); } catch (err) { return; }
                if (this.destroyed || at !== this.lookedAt) return;
                const was = this.noticed || { steps: {} };
                this.noticed = { steps: found.steps || {}, doubts: new Map((found.doubts || []).map((d) => [d.id, d])) };
                const ids = Object.keys(Object.assign({}, was.steps, this.noticed.steps));
                const moved = ids.filter((id) => JSON.stringify(was.steps[id]) !== JSON.stringify(this.noticed.steps[id]));
                moved.forEach((id) => { const local = this.local(id); local.version = (local.version || 0) + 1; });
                if (moved.length && !this.setupOpen) this.paintColumn();
            }, 400);
        }

        /** The notebook revision this page drew. Every op and Run carries it:
         *  the server refuses one on a step changed since in another window
         *  (QA-STATE-06). */
        revision() {
            return this.view && this.view.notebook ? this.view.notebook.revision : undefined;
        }

        /** PATCH `ops` with the drawn revision. A step changed elsewhere since:
         *  reload, show its new settings, and apply this window's change on top,
         *  once (the person's own edit is never dropped). */
        async patchOps(ops) {
            // Drawn from a remembered view: the revision is the server's once it has answered.
            if (this.stale) await this.ready;
            try {
                return await API.patch(this.notebookId, ops, this.revision());
            } catch (err) {
                if (!err || err.status !== 409 || err.code !== "stale_revision") throw err;
                const before = this.view;
                await this.loadView();
                this.reloadChanged(before, ops.map((o) => o.id).filter(Boolean));
                return API.patch(this.notebookId, ops, this.revision());
            }
        }

        /** Steps whose settings another window changed: their forms are drawn
         *  again from the server's copy (fields with unsaved typing keep it). */
        reloadChanged(before, ids, quiet) {
            const old = new Map(((before && before.notebook && before.notebook.cells) || []).map((c) => [c.id, c]));
            const differs = (c) => old.has(c.id) && JSON.stringify(old.get(c.id).params) !== JSON.stringify(c.params);
            // Said only when another window changed something this window had set. Not: the drafts a run that
            // finished meanwhile dropped (a gate step's Done, `_drop_saved_drafts`), nor a setting this window
            // left empty that the server filled with its default (a new step's Cell labels) (2026-12-11).
            const stamp = (c) => JSON.stringify([(c.run || {}).run_id, (c.run || {}).status, (c.run || {}).finished_at]);
            const elsewhere = this.view.notebook.cells.filter((c) => {
                const was = old.get(c.id);
                if (!was) return false;
                const ran = stamp(was) !== stamp(c), a = was.params || {}, b = c.params || {};
                return Object.keys({ ...a, ...b }).some((k) => a[k] != null && !(ran && k === "drafts") &&
                    // a subset renamed in the Subsets sheet: its step takes the name
                    !(c.tool === "subset" && (k === "name" || k === "node")) &&
                    JSON.stringify(a[k]) !== JSON.stringify(b[k]));
            });
            const changed = this.view.notebook.cells.filter((c) => (ids || []).includes(c.id) || differs(c));
            changed.forEach((c) => {
                const typed = this.pending.get(c.id);
                if (typed) Object.assign(c.params, typed);
                this.signatures.delete(c.id);
            });
            if (elsewhere.length && !quiet) this.toast("Settings changed in another window: the form shows them now.");
            return changed;
        }

        async op(op, options) {
            if (op.op === "set_collapsed") this.collapseNow(op);
            this.setSaving("saving");
            try {
                const answer = await this.patchOps([op]);
                this.setSaving("saved");
                if (!(options && options.quiet)) this.apply(answer.view);
                else this.view = this.keepUnsaved(answer.view);
                return answer;
            } catch (err) {
                // A refusal is not a failed save: the notebook is as it was.
                this.setSaving(err && err.status && err.status < 500 ? "saved" : "failed");
                const cellId = op.id && this.view.notebook.cells.some((c) => c.id === op.id) ? op.id : null;
                this.refusal(err, cellId ? { cell: cellId } : op.op === "add_cell" && op.tool ? { tool: op.tool } : null);
                return null;
            }
        }

        /** A refusal, shown by what it is: a locked guided step, one with a
         *  way forward (a dialog with its button), or a plain sentence. */
        //
        // C8 (UX-R2-02, PRINCIPLES-21): a refusal stays where it happened,
        // with role alert, until dismissed or fixed: on the step (`where.cell`),
        // on the tool row that was clicked (`where.tool`), else under the
        // notebook's title. Toasts only confirm; modals only ask before
        // something destructive.
        refusal(err, where) {
            if (err && err.code === "workflow_locked" && window.ScimapWorkflow) {
                window.ScimapWorkflow.refused(this, err);
                // A tab that drew an older state: draw the server's.
                this.loadView().then(() => this.apply(this.view)).catch(() => null);
                return;
            }
            const shown = err instanceof Error || (err && (err.message || err.code)) ? err : { message: String(err) };
            const w = where || {};
            if (w.cell && this.view.notebook.cells.some((c) => c.id === w.cell)) {
                this.local(w.cell).notice = shown;
                this.signatures.delete(w.cell);
                this.paintColumn();
                return;
            }
            if (w.tool && !this.collapsed && !(window.ScimapWorkflow && window.ScimapWorkflow.active(this))) {
                this.rowNotices = Object.assign({}, this.rowNotices, { [w.tool]: shown });
                this.paintSidebar();
                return;
            }
            this.pageNotice = shown;
            this.paintColumn();
        }

        // Fold or unfold at once, before the server answers, keeping the step's
        // head where it is on screen so the page does not jump under the pointer.
        collapseNow(op) {
            const cells = this.view.notebook.cells.filter((c) => !op.id || c.id === op.id);
            cells.forEach((c) => { if (Boolean(c.collapsed) !== Boolean(op.collapsed)) this.sliding.add(c.id); });
            const pinned = op.id ? this.cellNodes.get(op.id) : null;
            const scroller = this.column && this.column.closest(".sm-main") || this.column;
            const before = pinned ? pinned.getBoundingClientRect().top : null;
            cells.forEach((c) => { c.collapsed = Boolean(op.collapsed); });
            if (!op.id) (this.view.notebook.summaries || []).forEach((s) => { s.collapsed = Boolean(op.collapsed); });
            this.paintColumn();
            if (pinned && scroller) {
                const node = this.cellNodes.get(op.id);
                const after = node ? node.getBoundingClientRect().top : before;
                if (after !== before) scroller.scrollTop += after - before;
            }
            if (op.id && !op.collapsed) this.bringUp(op.id);
        }

        /** A step unfolded low on the page opened under the chat box: once it has drawn, bring it up to where it reads. */
        bringUp(id) {
            setTimeout(() => {
                const node = this.cellNodes.get(id);
                const main = this.follow && this.follow.main;
                if (!node || !main) return;
                const m = main.getBoundingClientRect(), r = node.getBoundingClientRect();
                if (r.bottom > m.bottom - 170 && r.top > m.top + m.height * 0.45) this.follow.goTo(id);
            }, 320);
        }

        /** A choice that adds settings pushed Run under the chat box: the step moves up, its head kept in view. */
        keepRun(id) {
            clearTimeout(this.keeping);
            this.keeping = setTimeout(() => {
                const node = this.cellNodes.get(id), main = this.follow && this.follow.main;
                const cell = this.view.notebook.cells.find((c) => c.id === id);
                const foot = node && node.querySelector(".sm-stepbar");
                if (!foot || !main || !cell || cell.run) return;
                const m = main.getBoundingClientRect(), chat = document.querySelector(".sm-as-dock:not([hidden])");
                const floor = chat ? chat.getBoundingClientRect().top : m.bottom - 170;
                const under = foot.getBoundingClientRect().bottom + 12 - floor;
                const room = node.getBoundingClientRect().top - m.top - 12;
                if (under > 0 && room > 0) main.scrollBy({ top: Math.min(under, room), behavior: "smooth" });
            }, 450);
        }

        // `auto`: a form's own save (defaults it filled in), not the person's
        // change, so a step picked and left untouched stays replaceable.
        setParams(cellId, params, immediate, auto) {
            const merged = Object.assign(this.pending.get(cellId) || {}, params);
            if (!this.pendingAuto) this.pendingAuto = new Set();
            if (auto && !this.pending.has(cellId)) this.pendingAuto.add(cellId);
            else if (!auto) this.pendingAuto.delete(cellId);
            this.pending.set(cellId, merged);
            if (!auto) this.keepRun(cellId);
            const cell = this.view.notebook.cells.find((c) => c.id === cellId);
            if (cell) Object.assign(cell.params, params);
            // A setting changed: the refusal of the last Run was about the old ones.
            const local = !auto && this.local(cellId);
            if (local && local.notice && local.notice.code === "invalid_input") {
                local.notice = null;
                const at = this.cellNodes.get(cellId);
                if (at) at.querySelectorAll(".sm-notice").forEach((x) => x.remove());
            }
            this.setSaving("saving");
            clearTimeout(this.flushTimer);
            this.flushTimer = setTimeout(() => this.flush(), immediate ? 0 : 600);
        }

        /** One PATCH at a time: a second sent while the first is out carries the
         *  same revision and is refused as "changed in another window" (409). */
        async flush() {
            clearTimeout(this.flushTimer);
            while (this.flushing) await this.flushing;
            if (!this.pending.size) return;
            const out = this.sendPending();
            this.flushing = out;
            try {
                await out;
            } finally {
                if (this.flushing === out) this.flushing = null;
            }
        }

        async sendPending() {
            const sent = new Map(this.pending);
            const auto = this.pendingAuto || new Set();
            const ops = Array.from(sent.entries()).map(([id, params]) =>
                (auto.has(id) ? { op: "set_params", id, params, auto: true } : { op: "set_params", id, params }));
            this.pending.clear();
            auto.clear();
            this.inflight = sent;
            try {
                const answer = await this.patchOps(ops);
                this.inflight = null;
                this.view = this.keepUnsaved(answer.view);
                this.setSaving(this.pending.size ? "saving" : "saved");
                // A Result name left empty follows the settings: the name the next run writes.
                sent.forEach((_params, id) => this.refreshDefaultLabel(id));
                // Settings changes alter what a form offers (a method's fields,
                // a column's choices) but never what a step shows, so only the
                // sidebar is repainted; the form already shows what was typed.
                if (this.sidebar) this.paintSidebar();
                if (this.signatures.size && this.column) this.paintColumn();
                // Another function is another analysis: the panel names and words it anew. A step with no plot shows
                // its settings there, so they follow what was just chosen.
                if (this.inspector && ((this.inspector.target || {}).kind === "step"
                    || Array.from(sent.values()).some((p) => "function" in p))) this.inspector.paint();
            } catch (err) {
                this.inflight = null;
                const refused = err && err.status && err.status < 500 && err.status !== 409;
                if (!refused) {
                    // Not saved (Plexora unreachable): kept, and sent again on
                    // reconnect; typing since then wins (QA-STATE-11).
                    sent.forEach((params, id) => this.pending.set(id, Object.assign({}, params, this.pending.get(id) || {})));
                }
                this.setSaving(refused ? "saved" : "failed");
                this.refusal(err);
            }
        }

        /** Settings typed here that no server answer holds yet (waiting to be sent, or on the wire), laid over a
         *  view that arrives meanwhile: a poll, the focus check, another op's answer. A step drawn again from that
         *  view shows what was typed, not the field as it was (a Name groups name accepted, then a redraw put the
         *  suggestion back as the placeholder while the name was saved). */
        keepUnsaved(view) {
            const cells = (view && view.notebook && view.notebook.cells) || [];
            [this.inflight, this.pending].forEach((edits) => {
                if (edits) edits.forEach((params, id) => {
                    const cell = cells.find((c) => c.id === id);
                    if (cell) cell.params = Object.assign({}, cell.params || {}, params);
                });
            });
            return view;
        }

        /** An empty Result name field shows the name the settings now give (`default_label`). */
        refreshDefaultLabel(cellId) {
            const cell = ((this.view.notebook || {}).cells || []).find((c) => c.id === cellId);
            if (!cell || !this.root) return;
            const name = this.defaultLabel(cell);
            this.root.querySelectorAll("input.sm-label-input").forEach((input) => {
                if (input.dataset.cell !== cellId || !input.classList.contains("is-default") || document.activeElement === input) return;
                input.value = name;
                input.placeholder = name;
                input.dataset.fallback = name;
            });
        }

        setSaving(state) {
            this.saveState = state;
            this.paintSaved();
            // Run waits while anything is unsaved (QA-STATE-11).
            if (this.root) this.root.classList.toggle("sm-unsaved", state === "failed" && this.pending.size > 0);
        }

        // A tool picked from the list (or a suggestion) takes the stage: every
        // other step folds to its one-line head, and the new one opens at the
        // top of the column, ready to set up.
        /** The server moved the data new steps start on (Prepare left cells
         *  out, a Subset was made): follow it. A pick in the top bar holds until then. */
        followDataCurrent() {
            const nb = (this.view && this.view.notebook) || {};
            // A subset chosen for analysis counts from the moment it is chosen, not once it is made.
            const server = (nb.data_pending && nb.data_pending.id) || nb.data_current || "main";
            if (server !== this.serverCurrent) {
                const first = this.serverCurrent === undefined;
                this.serverCurrent = server;
                this.dataCurrent = server;
                this.dataPickedOver = null;
                // Said, not only switched: the top bar's data changes under the person's eyes.
                const entry = this.dataById(server);
                const quiet = this.quietDataSwitch === server;
                this.quietDataSwitch = null;
                if (!first && entry && server !== "main") this.flashDataPicker = true;
                if (!first && entry && server !== "main" && !quiet) {
                    this.toast("New steps now use " + entry.name + (entry.n_cells ? " · " + n(entry.n_cells) + " cells" : ""));
                    this.flashDataPicker = true;
                }
            }
        }

        /** The step the last tool pick added, while it is still unused (the
         *  server's `staged`: no run, no setting changed, not moved). */
        unusedPick() {
            const cells = this.view.notebook.cells;
            const mine = cells.find((c) => c.id === this.stagedId);
            const found = mine && mine.staged ? mine : cells.filter((c) => c.staged).pop();
            if (!found || found.run || found.job_id || ["running", "queued"].includes(found.state)) return null;
            return found;
        }

        // `opts.stage`: a tool picked from the list. Picked in place of an
        // unused pick, it takes that step's place instead of adding another,
        // so only steps in use stay in the column.
        //
        // A pick already on its way is the same pick: clicking UMAP again while
        // the server adds it returns that request instead of adding a second
        // step (2026-12-16: a slow answer and three clicks made two UMAP steps).
        // Every row naming the tool says it is being added until the answer.
        addTool(toolId, params, after, opts) {
            const Sheet = window.ScimapSubsetSheet;
            if (toolId === "subset" && !Object.keys(params || {}).length && !(opts && opts.views) && Sheet && Sheet.available(this)) {
                // A subset is made on its own sheet: an empty step with one button to it was a stop on the way.
                const from = after && this.view.notebook.cells.find((c) => c.id === after);
                const run = (from && from.tool === "regions" && from.run && from.run.effective) || {};
                const value = ((run.regions || {}).categories || [])[0];
                this.openSubsets(null, null, { data: (from && from.data_id) || this.dataCurrent || "main", column: run.label, value });
                return Promise.resolve(null);
            }
            const key = JSON.stringify([toolId, params || {}, after || null, (opts && opts.views) || null]);
            this.adding = this.adding || new Map();
            if (this.adding.has(key)) return this.adding.get(key);
            // The rail's row and the analysis library's card (a sheet, outside the workspace's root).
            const rows = () => [...document.querySelectorAll("[data-tool]")]
                .filter((node) => node.getAttribute("data-tool") === toolId);
            const mark = (on) => rows().forEach((node) => {
                node.classList.toggle("is-adding", on);
                if (on) node.setAttribute("aria-busy", "true");
                else node.removeAttribute("aria-busy");
            });
            mark(true);
            const done = this.addToolNow(toolId, params, after, opts).finally(() => {
                this.adding.delete(key);
                mark(false);
            });
            this.adding.set(key, done);
            return done;
        }

        async addToolNow(toolId, params, after, opts) {
            this.followDataCurrent();
            const op = { op: "add_cell", tool: toolId, params: params || {}, after: after || null };
            // A shortcut row (Cell density): the step opens on that view.
            if (opts && opts.views) op.views = opts.views;
            // A result's own offer (Merge 3 and 4, Leave flagged cells out): the
            // guided analysis does not hold it back for a later step.
            if (opts && opts.offer) op.offer = true;
            let prior = null;
            if (opts && opts.stage && toolId !== "prepare") {
                op.staged = true;
                // Typing not yet saved counts as use: send it first.
                if (this.pending.size) await this.flush();
                prior = this.unusedPick();
                const inUse = this.dataCurrent || this.view.notebook.data_current || "main";
                if (!after && !Object.keys(params || {}).length && !op.views &&
                    !(prior && prior.tool === toolId && (prior.data_id || "main") === inUse)) {
                    // One added before and never run or set (a page opened again forgets the pick) is that step too.
                    prior = this.view.notebook.cells.find((c) => c.tool === toolId && c.state === "idle" && !c.run &&
                        !Object.keys(c.params || {}).length && (c.data_id || "main") === inUse) || prior;
                }
                if (prior && prior.tool === toolId && (prior.data_id || "main") === inUse && !after &&
                    !Object.keys(params || {}).length && !op.views) {
                    // The same tool again, on the data in use: the step already there is the one. On other
                    // data it is replaced, or the pick would quietly go back to the data before.
                    if (prior.collapsed) await this.op({ op: "set_collapsed", id: prior.id, collapsed: false });
                    this.select(prior.id);
                    requestAnimationFrame(() => this.stage(prior.id));
                    return prior.id;
                }
                if (prior) op.replace_staged = prior.id;
            }
            // The data the top bar's picker names, unless it is the server's own choice already.
            const known = (this.view.data || []).some((d) => d.id === this.dataCurrent);
            if (known && this.dataCurrent !== (this.view.notebook.data_current || "main")) op.data_id = this.dataCurrent;
            // What follows a subset works on its cells, whichever data is in use now.
            const made = after && this.view.notebook.cells.find((c) => c.id === after && c.tool === "subset") ? "d_" + after : null;
            if (made && (this.view.data || []).some((d) => d.id === made)) op.data_id = made;
            const answer = await this.op(op);
            const id = answer && answer.created && answer.created[0];
            if (!id) return;
            if (op.staged) this.stagedId = id;
            if (prior && (answer.replaced || []).includes(prior.id)) {
                // Same slot, same selection: the new tool simply stands where the old one stood.
                if (this.selectedId === prior.id) this.select(id);
            }
            const others = this.view.notebook.cells.filter((c) => c.id !== id && !c.collapsed &&
                c.state !== "running" && c.state !== "queued");
            if (others.length) {
                // The steps before fold away with a slide, not a jump, so the move on reads as one motion.
                others.forEach((c) => { c.collapsed = true; this.sliding.add(c.id); });
                this.paintColumn();
                API.patch(this.notebookId, others.map((c) => ({ op: "set_collapsed", id: c.id, collapsed: true })))
                    .then((a) => { this.view = this.keepUnsaved(a.view); }).catch(() => {});
            }
            requestAnimationFrame(() => this.stage(id));
            return id;
        }

        /** A refusal's "Show composition per image by condition": the Composition step already on the page
         *  switches to that view and comes into sight; with none, one is added on that view and run. */
        async showStepView(toolId, viewId, opts) {
            const cells = this.view.notebook.cells.filter((c) => c.tool === toolId);
            const cell = cells.find((c) => c.state === "done") || cells[0];
            if (!cell) {
                const id = await this.addTool(toolId, {}, null, { offer: true, views: [{ id: viewId, view: viewId, opts: opts || {} }] });
                if (id) this.run(id);
                return id;
            }
            if (cell.collapsed) await this.op({ op: "set_collapsed", id: cell.id, collapsed: false });
            this.select(cell.id);
            requestAnimationFrame(() => this.stage(cell.id));
            if (cell.state !== "done") {
                this.toast((this.tools[toolId] || {}).name + " needs running first.");
                return cell.id;
            }
            // The step's views are known once its result is drawn.
            const V = window.ScimapViews;
            for (let i = 0; i < 60 && V && !V.step(cell.id); i++) await new Promise((r) => setTimeout(r, 100));
            if (V && V.show(cell.id, viewId, opts)) return cell.id;
            // A result made before the column was in the sample details does not offer the view yet: it is
            // run again on that view.
            await this.op({ op: "set_views", id: cell.id, views: [{ id: viewId, view: viewId, opts: opts || {} }] });
            this.run(cell.id);
            return cell.id;
        }

        stage(cellId) {
            const node = this.cellNodes.get(cellId);
            const scroller = this.column && this.column.closest(".sm-main");
            if (!node || !scroller) return;
            const place = (behavior) => {
                const at = this.cellNodes.get(cellId) || node;
                const top = at.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 16;
                if (Math.abs(top - scroller.scrollTop) > 2) scroller.scrollTo({ top: Math.max(0, top), behavior });
            };
            place("smooth");
            // The steps above fold away meanwhile, so where it stands is looked at again.
            if (this.follow && this.follow.holdAt) this.follow.holdAt(cellId, node, () => place("auto"));
            // The last step cannot reach the reading line, so the sidebar is told, not left to follow the scroll.
            if (this.follow) this.follow.lookAt(cellId);
            node.classList.add("is-flash");
            setTimeout(() => node.classList.remove("is-flash"), 900);
        }

        /** The Run button that was pressed answers at once: a spinner and
         *  "Starting…" until the step's own progress line takes over (a run
         *  is queued by the server, which can take a moment to answer). */
        startingRun(cellId) {
            const node = this.cellNodes.get(cellId);
            // The footer's primary carries `data-run` (its words are the tool's own: "Run clustering").
            // A primary that opens a sheet or the setup (`data-opens`: Prepare data, Add ROIs) never says "Starting…".
            const btn = node && (node.querySelector("[data-run]:not(:disabled)") || node.querySelector(".sm-run-row .sm-btn-primary:not([data-opens])") ||
                [...node.querySelectorAll("button")].find((b) => /^(Run( again| as v\d+)?|Rerun|Retry)$/.test(b.textContent.trim())));
            if (!btn || btn.disabled) return () => {};
            const before = Array.from(btn.childNodes);
            btn.disabled = true;
            btn.classList.add("is-starting");
            btn.replaceChildren(h("span.sm-spin"), h("span", null, "Starting…"));
            if (node) node.classList.add("is-starting");
            return () => {
                if (!btn.isConnected) return;
                btn.disabled = false;
                btn.classList.remove("is-starting");
                btn.replaceChildren(...before);
                if (node) node.classList.remove("is-starting");
            };
        }

        async run(cellId, body) {
            const undoStart = this.startingRun(cellId);
            await this.flush();
            if (this.pending.size) {
                // A setting the server never got: Run would use the old value.
                undoStart();
                this.toast("Not saved yet. Reconnecting…");
                return;
            }
            if (this.stale) await this.ready;
            // Compare groups' pre-filled choices stand in its form: running with them says yes to them (RC-5).
            const ask = (this.view.notebook.cells.find((c) => c.id === cellId) || {}).confirm;
            if (ask) await this.op({ op: "set_params", id: cellId, params: { by: ask.by, replicate: ask.replicate, confirmed: true } });
            const local = this.local(cellId);
            local.editing = false;
            local.notice = null;
            // The step run is the one looked at: its result comes up when it is done (follow.ranHere).
            if (this.follow && this.follow.lookAt && this.selectedId === cellId) this.follow.lookAt(cellId);
            try {
                const answer = await API.run(this.notebookId, cellId, Object.assign({ revision: this.revision() }, body || {}));
                this.apply(answer.view);
            } catch (err) {
                undoStart();
                if (err && err.status === 409 && err.code === "stale_revision") {
                    // The step's settings changed in another window: its form
                    // reloads, and nothing runs until the person looks.
                    const before = this.view;
                    await this.loadView();
                    this.reloadChanged(before, [cellId], true);
                    this.apply(this.view);
                    this.toast("This step's settings changed in another window. Check them, then run again.");
                    return;
                }
                const asks = err.detail && (err.detail.reason === "clash" || err.detail.reason === "shared");
                if (err.code === "license_required" || err.status === 402 || asks) {
                    const cell = this.view.notebook.cells.find((c) => c.id === cellId);
                    if (cell) {
                        cell.run = Object.assign({}, cell.run || {}, { status: "failed", error: { code: err.code, message: err.message, detail: err.detail }, previous: Cells().shownRun(cell) });
                        cell.state = "failed";
                        this.signatures.delete(cellId);
                        this.paintColumn();
                        this.setupRefused(cellId, err);
                        return;
                    }
                }
                this.refusal(err, { cell: cellId });
                this.setupRefused(cellId, err);
            }
        }

        /** A refusal while the setup sheet shows Prepare running (UX-R5-11, M14):
         *  the sheet goes back to Review with the refusal and its buttons there. */
        setupRefused(cellId, err) {
            if (!this.setupOpen || !this.setupView) return;
            const cell = this.view.notebook.cells.find((c) => c.id === cellId);
            if (cell && cell.tool === "prepare") this.setupView.refused(err);
        }

        async runAll(unverified, outdated) {
            await this.flush();
            try {
                const answer = await API.runAll(this.notebookId, unverified, outdated);
                // C8 (PRINCIPLES-21): every refused step says so on itself,
                // and the list of them stays under the title.
                const refused = (answer.queued || []).filter((q) => q.error && q.cell_id);
                refused.forEach((q) => {
                    this.local(q.cell_id).notice = q.error;
                    this.signatures.delete(q.cell_id);
                });
                if (refused.length) {
                    const names = refused.map((q) => {
                        const c = answer.view.notebook.cells.find((x) => x.id === q.cell_id);
                        return c ? "step " + (answer.view.notebook.cells.indexOf(c) + 1) + " (" + window.ScimapFunction.toolOf(c, this.tools).name + ")" : "a step";
                    });
                    // A refused Statistics step does not stop the steps after it (they ran): only say "stopped"
                    // when nothing was queued.
                    const ran = (answer.queued || []).some((q) => q.job_id);
                    this.pageNotice = { code: "precondition_missing", title: ran ? "Some steps did not run" : "Run all stopped",
                        message: (refused.length === 1 ? "Needs attention: " : refused.length + " steps need attention: ") + names.join(", ") + "." };
                } else {
                    this.pageNotice = null;
                }
                this.apply(answer.view);
            } catch (err) {
                this.refusal(err);
            }
        }

        async cancel(cellId) {
            try {
                const answer = await API.cancel(this.notebookId, cellId);
                this.apply(answer.view);
            } catch (err) {
                this.refusal(err, { cell: cellId });
            }
        }

        // -- polling ---------------------------------------------------------------

        busy() {
            return this.view && (this.view.running.length ||
                this.view.notebook.cells.some((c) => c.state === "queued" || c.state === "running"));
        }

        // Plexora is the one source of truth for projects and datasets: when a
        // record changes anywhere (the viewer, the home page, another tab), the
        // notebook re-reads its data and Prepare redraws.
        watchRecords() {
            clearTimeout(this.recordsTimer);
            if (this.destroyed) return;
            this.recordsTimer = setTimeout(async () => {
                if (!document.hidden) {
                    try {
                        const answer = await API.stamp(this.notebookId);
                        // A message sent from another tab: its answer shows here too.
                        if (this.assistant && answer.talk !== this.talkStamp) {
                            if (this.talkStamp !== undefined) this.assistant.elsewhere();
                            this.talkStamp = answer.talk;
                        }
                        // Reachable again with settings the server never got:
                        // send them now (QA-STATE-11).
                        if (this.pending.size && this.saveState === "failed") await this.flush();
                        // The notebook changed in another window or by an agent:
                        // draw the server's copy; a changed form says so (QA-STATE-06).
                        const mine = this.revision();
                        if (answer.revision != null && mine != null && answer.revision > mine && !this.pending.size) {
                            const before = this.view;
                            await this.loadView();
                            this.reloadChanged(before, []);
                            this.apply(this.view);
                        }
                        // Gates moved in the viewer (or by an agent): the view
                        // marks Cell types from gates outdated, and an open
                        // Gate cells step takes the stored gates on.
                        const gatesMoved = this.gatesStamp !== undefined && answer.gates !== this.gatesStamp;
                        this.gatesStamp = answer.gates;
                        if (gatesMoved) {
                            this.apply((await API.view(this.notebookId)).view);
                            if (window.ScimapGate) {
                                const ctx = this.ctx();
                                this.view.notebook.cells.filter((c) => c.tool === "gate")
                                    .forEach((c) => window.ScimapGate.reload(c, ctx));
                            }
                        }
                        // Regions changed in the viewer: the notebook noted it
                        // (and follows when idle); the steps say what changed.
                        const regionsMoved = this.regionsStamp !== undefined && answer.regions !== this.regionsStamp;
                        const pendingNow = JSON.stringify(answer.regions_pending || {});
                        const pendingMoved = this.regionsPending !== undefined && pendingNow !== this.regionsPending;
                        this.regionsStamp = answer.regions;
                        this.regionsPending = pendingNow;
                        if ((regionsMoved || pendingMoved) && !gatesMoved) {
                            if (window.ScimapRegions) window.ScimapRegions.reset();
                            this.apply((await API.view(this.notebookId)).view);
                            this.view.notebook.cells.filter((c) => c.tool === "regions").forEach((c) => this.rerender(c.id));
                            if (this.busy()) this.schedulePoll();
                        }
                        if (this.recordsStamp && answer.stamp !== this.recordsStamp) {
                            this.recordsStamp = answer.stamp;
                            const fresh = await API.view(this.notebookId);
                            this.apply(fresh.view);
                            const prepare = this.view.notebook.cells.find((c) => c.tool === "prepare");
                            if (this.setupOpen && this.setupView) {
                                this.setupView.refresh();
                            } else if (prepare) {
                                const local = this.local(prepare.id);
                                local.data = null;
                                // An edit open under a project's row is kept.
                                if (!local.editing) this.rerender(prepare.id);
                            }
                        } else {
                            this.recordsStamp = answer.stamp;
                        }
                    } catch (err) { /* the next tick tries again */ }
                }
                this.watchRecords();
            }, 4000);
        }

        schedulePoll() {
            clearTimeout(this.pollTimer);
            if (this.destroyed || !this.busy()) return;
            const delay = document.hidden ? 3000 : 1000;
            this.pollTimer = setTimeout(async () => {
                try {
                    const answer = await API.view(this.notebookId);
                    this.apply(answer.view);
                } catch (err) {
                    this.schedulePoll();
                }
            }, delay);
        }

        // -- the viewer ------------------------------------------------------------

        viewerHref(project, query) {
            const root = this.base.replace(/\/plugins\/scimap$/, "");
            return root + "/" + encodeURIComponent(project) + (query ? "?" + query : "");
        }

        leaveReturn() {
            // The ROI sheet, when open, opens again on the way back.
            if (window.ScimapRegions) window.ScimapRegions.keepSheet(this);
            // Any trip but gating's own (openViewer sets it again after this): its card is not this trip's.
            try {
                window.sessionStorage.removeItem(GATING_KEY);
                window.sessionStorage.removeItem("plexora:scimap-live");
            } catch (err) { /* nothing was kept */ }
            try {
                window.sessionStorage.setItem(RETURN_KEY, JSON.stringify({
                    notebook_id: this.notebookId, href: window.location.pathname,
                    scroll: this.main ? this.main.scrollTop : 0,
                    title: this.view.notebook.title,
                }));
            } catch (err) { /* the trip still works */ }
        }

        /** The viewer's gating Done for a Cell types step (scimapViewerReturn.js `REGATE_KEY`): that step
         *  opened, and recomputed when the gates changed. Once. */
        afterRegate() {
            let note = null;
            try { note = JSON.parse(window.sessionStorage.getItem(REGATE_KEY) || "null"); } catch (err) { note = null; }
            if (!note || note.notebook_id !== this.notebookId) return;
            try { window.sessionStorage.removeItem(REGATE_KEY); } catch (err) { /* it expires */ }
            if (Date.now() - (note.at || 0) > 6 * 60 * 60 * 1000 || !note.cell) return;
            requestAnimationFrame(() => Cells().recompute(note.cell, this.ctx()));
        }

        restoreReturn() {
            try {
                const note = JSON.parse(window.sessionStorage.getItem(RETURN_KEY) || "null");
                if (note && note.notebook_id === this.notebookId && this.main && note.scroll) {
                    requestAnimationFrame(() => requestAnimationFrame(() => { this.main.scrollTop = note.scroll; }));
                }
            } catch (err) { /* nothing to restore */ }
        }

        go(href) {
            if (window.ScimapRegionSheet) window.ScimapRegionSheet.stay();
            this.flush();
            if (window.PlexoraGuide) window.PlexoraGuide.flush();
            if (window.PlexoraRouter && typeof window.PlexoraRouter.go === "function") window.PlexoraRouter.go(href);
            else window.location.href = href;
        }

        /** D6: a table-only project asks for its image before the viewer opens on it (the link dialog,
         *  ScimapWorkflow.linkImage). True when it asked: the caller goes no further. Every way to the viewer
         *  goes through here. */
        askImageFirst(project) {
            if (!project || !(this.view.images_missing || []).includes(project) || !window.ScimapWorkflow) return false;
            window.ScimapWorkflow.linkImage(this, project);
            return true;
        }

        async viewInViewer(cellId, body) {
            await this.flush();
            try {
                const answer = await API.show(this.notebookId, cellId, body || {});
                if (this.askImageFirst(answer.project)) return;
                this.leaveReturn();
                // Gate cells opens the viewer's gating panel, its quadrant
                // shown as the selection over it.
                const query = body && body.tool ? "tool=" + encodeURIComponent(body.tool)
                    : answer.annotation ? "tool=cell_explorer" : "";
                this.go(this.viewerHref(answer.project, query));
            } catch (err) {
                this.refusal(err);
            }
        }

        /** A map in the image viewer as it is shown (the share button of every tissue map): the server records
         *  what to colour (the step's map, else the notebook's), and `note` -- where the map looks, the image's
         *  channels and cells -- waits for the viewer page (scimapViewerReturn.js applies it once). */
        async openMapInViewer(cellId, body, note) {
            await this.flush();
            try {
                const answer = cellId ? await API.show(this.notebookId, cellId, body || {})
                    : await API.showMap(this.notebookId, body || {});
                if (this.askImageFirst(answer.project)) return;
                try {
                    window.sessionStorage.setItem("plexora:scimap-handoff",
                        JSON.stringify(Object.assign({ project: answer.project, t: Date.now() }, note || {})));
                } catch (err) { /* private mode: the viewer opens where it was */ }
                this.leaveReturn();
                this.go(this.viewerHref(answer.project, answer.annotation ? "tool=cell_explorer" : ""));
            } catch (err) {
                this.refusal(err);
            }
        }

        // The same embedding in a window over the tissue: the viewer script
        // (scimapEmbedWindow.js) reads this note and opens it there.
        openEmbedding(cellId, handoff) {
            try {
                window.sessionStorage.setItem("plexora:scimap-embed", JSON.stringify(Object.assign({ open: true }, handoff)));
            } catch (err) { /* the viewer offers it from Cell Explorer too */ }
            this.viewInViewer(cellId, {});
        }

        viewColumn(column, focus) {
            const producer = this.view.notebook.cells.find((c) => {
                const run = Cells().shownRun(c);
                return run && run.effective && run.effective.label === column;
            });
            if (producer) {
                this.viewInViewer(producer.id, { focus });
                return;
            }
            this.toast("That column came with the data; open it in Cell Explorer from the viewer.");
        }

        /** The projects the viewer opens on: those the cells are on, so after Separate samples each piece's own,
         *  whose dataset the viewer walks (server: images.viewer_projects); the notebook's own before Prepare. */
        viewerProjects() {
            const own = (this.view.viewer_projects || []).filter(Boolean);
            return own.length ? own : this.view.notebook.context.projects;
        }

        /** `options`: `tool` to open there; `project` to open on (else the last one); for gating, `marker` to
         *  open the gate on and `cell`, the Cell types step whose Done recomputes; `note`, the map's view to show
         *  (its box and channels, as openMapInViewer's). */
        openViewer(options) {
            const o = options || {};
            const projects = this.viewerProjects();
            // None asked for: one with a tissue image, so a table-only sample is not asked for its image first.
            const missing = this.view.images_missing || [];
            const pictured = projects.filter((p) => !missing.includes(p));
            const open = pictured.length ? pictured : projects;
            const project = o.project && projects.includes(o.project) ? o.project
                : open.includes(this.lastProject) ? this.lastProject : open[0];
            if (this.askImageFirst(project)) return;
            this.leaveReturn();
            if (o.tool === "gating") this.noteGating(projects, Object.assign({}, o, { project }));
            if (o.note) {
                try {
                    window.sessionStorage.setItem("plexora:scimap-handoff",
                        JSON.stringify(Object.assign({ project, t: Date.now() }, o.note)));
                } catch (err) { /* the viewer opens where it was */ }
            }
            this.go(this.viewerHref(project, o.tool ? "tool=" + o.tool : ""));
        }

        /** What the project's own table, and so the viewer, calls a marker (markernames.py). */
        nameInViewer(marker, project) {
            const here = (((this.view && this.view.working) || {}).marker_names || {})[project] || {};
            return Object.keys(here).find((own) => here[own] === marker) || marker;
        }

        /** Off to gate in the viewer (the Cell types route Gate in the image viewer, a marker's Set gate): the
         *  viewer's card names this notebook, on every image of `projects`, and its Done comes back here -- and,
         *  for a guided step of gating still open, marks it done (scimapViewerReturn.js, workflow op `done`). */
        noteGating(projects, options) {
            const o = options || {};
            const stages = ((this.view && this.view.workflow) || {}).stages || [];
            const st = stages.find((s) => s.tool === "gating" && s.status !== "done") || null;
            try {
                window.sessionStorage.setItem(GATING_KEY, JSON.stringify({
                    notebook_id: this.notebookId, title: this.view.notebook.title, projects: projects || [],
                    stage: st ? st.id : null, step: st ? st.index : null, at: Date.now(),
                    // From a Cell types step's Edit gates: the gate to open first, on that image, and the step
                    // Done recomputes (scimapViewerReturn.js, then afterRegate here).
                    marker: o.marker ? this.nameInViewer(o.marker, o.project) : null, marker_project: o.marker ? o.project || null : null,
                    cell: o.cell || null, cell_name: o.cellName || null,
                    // Left out of analysis at Prepare: not offered as gates there (scimapViewerReturn.js's
                    // PlexoraGatingScope), as the notebook's own Gate step does not offer them.
                    markers_left_out: ((this.view && this.view.working) || {}).markers_left_out || [],
                }));
            } catch (err) { /* the viewer opens without its card */ }
        }

        // C10 (BEGINNER-05): the project chip is a switcher. A dataset lists its
        // projects; every notebook can open another project or dataset, or
        // make a dataset, as the landing card does.
        async projectPicker(anchor) {
            const context = this.view.notebook.context;
            const w = this.view.working || {};
            const items = [];
            if (!w.exists && !this.setupOpen && context.kind !== "dataset") {
                items.push({ label: "Set up the data", icon: "sliders", onSelect: () => this.openSetup() });
                items.push({ sep: true });
            }
            if (context.kind === "dataset") {
                items.push({ label: "Open a project in the viewer", heading: true });
                this.viewerProjects().forEach((p) => items.push({ label: p, icon: "image", onSelect: () => {
                    this.lastProject = p;
                    this.leaveReturn();
                    this.go(this.viewerHref(p, ""));
                } }));
                items.push({ label: "Manage dataset", icon: "layers", onSelect: () => this.manageDataset() });
                items.push({ sep: true });
            }
            items.push({ label: "Switch to", heading: true });
            items.push({ label: "Open project…", icon: "image", onSelect: () => this.pickPlace(anchor, "project") });
            items.push({ label: "Open dataset…", icon: "layers", onSelect: () => this.pickPlace(anchor, "dataset") });
            items.push({ label: "Create dataset", icon: "plus", onSelect: () => this.createDataset() });
            this.menu(anchor, items);
        }

        createDataset() {
            if (window.PlexoraDatasetBuilder && typeof window.PlexoraDatasetBuilder.open === "function") {
                window.PlexoraDatasetBuilder.open();
            } else {
                this.go(this.base.replace(/\/plugins\/scimap$/, "") + "/?tab=datasets");
            }
        }

        manageDataset() {
            const context = this.view.notebook.context;
            if (window.PlexoraOpenProject && typeof window.PlexoraOpenProject.open === "function") {
                window.PlexoraOpenProject.open(context.id);
            } else {
                this.go(this.base.replace(/\/plugins\/scimap$/, "") + "/");
            }
        }

        async pickPlace(anchor, kind) {
            const places = this.places || await API.places();
            this.places = places;
            const items = [];
            if (kind === "project") {
                const withTable = places.projects.filter((p) => p.has_table);
                if (!withTable.length) items.push({ label: "No project has a cell table yet", disabled: true });
                withTable.forEach((p) => items.push({ label: p.name, icon: "image", onSelect: () => this.openContext("project", p.name) }));
            } else {
                if (!places.datasets.length) items.push({ label: "No datasets yet", disabled: true });
                places.datasets.forEach((d) => items.push({ label: d.name, hint: d.projects.length + " projects", icon: "layers",
                    onSelect: () => this.openContext("dataset", d.id) }));
            }
            this.menu(anchor, items, { scroll: true });
        }

        // A project chosen here is chosen for itself: `only=1` keeps the server from opening the
        // dataset it is in, as it does for the viewer's Tools row (routes.notebook_page).
        openContext(kind, ref) {
            // From "New notebook…" (the start page at ?new=1): a new notebook, never the one
            // the data already has (2026-12-22: it opened the existing notebook).
            const fresh = new URLSearchParams(window.location.search).get("new") === "1";
            window.location.href = this.base + "/notebook?" + kind + "=" + encodeURIComponent(ref)
                + (kind === "project" ? "&only=1" : "") + (fresh ? "&new=1" : "");
        }

        goNotebook(id) {
            window.location.href = this.base + "/notebook/" + encodeURIComponent(id);
        }

        // -- menus, popovers, dialogs ------------------------------------------------

        closeFloating() {
            if (window.ScimapUi) window.ScimapUi.close();
            this.closeOwnFloating();
        }

        // A menu of the page's own; the shared popovers (scimapUi.js) close it
        // as they open, by the "scimap:float" event.
        closeOwnFloating() {
            if (this.floating) {
                this.floating.remove();
                this.floating = null;
            }
            if (this.floatingAnchor) this.floatingAnchor.classList.remove("is-open");
            this.floatingAnchor = null;
            document.removeEventListener("pointerdown", this.outside, true);
        }

        place(node, anchor) {
            this.root.append(node);
            const r = anchor.getBoundingClientRect();
            const w = node.offsetWidth;
            const hgt = node.offsetHeight;
            let left = Math.min(r.left, window.innerWidth - w - 12);
            if (r.right - w > 12 && r.left + w > window.innerWidth - 12) left = r.right - w;
            let top = r.bottom + 6;
            if (top + hgt > window.innerHeight - 12) top = Math.max(12, r.top - hgt - 6);
            node.style.left = Math.max(12, left) + "px";
            node.style.top = top + "px";
            this.floating = node;
            this.floatingAnchor = anchor;
            anchor.classList.add("is-open");
            this.outside = (e) => {
                if (!node.contains(e.target) && !anchor.contains(e.target)) this.closeFloating();
            };
            setTimeout(() => document.addEventListener("pointerdown", this.outside, true), 0);
        }

        menu(anchor, items, options) {
            if (this.floatingAnchor === anchor) {
                this.closeFloating();
                return;
            }
            this.closeFloating();
            const node = h("div.sm-menu", { role: "menu" });
            if (options && options.scroll) {
                // As tall as the room under the anchor allows: a fixed 360 px cut the last item in half.
                const below = window.innerHeight - anchor.getBoundingClientRect().bottom - 24;
                node.style.maxHeight = Math.max(240, Math.min(560, below)) + "px";
                node.style.overflow = "auto";
            }
            items.forEach((item) => {
                if (item.sep) node.append(h("div.sm-menu-sep"));
                else if (item.heading) node.append(h("div.sm-menu-label", null, item.label));
                else {
                    node.append(h("button.sm-menu-item" + (item.danger ? ".is-danger" : "") + (item.current ? ".is-current" : ""), {
                        type: "button", role: "menuitem", disabled: item.disabled || null, title: item.title || null, "data-tooltip": item.tip || null,
                        onclick: () => { this.closeFloating(); if (item.onSelect) item.onSelect(); },
                    }, item.icon ? icon(item.icon) : h("span.sm-ic"), h("span", null, item.label),
                    item.hint ? h("span.sm-menu-hint", null, item.hint) : null));
                }
            });
            this.place(node, anchor);
            const first = node.querySelector(".sm-menu-item:not(:disabled)");
            if (first) first.focus({ preventScroll: true });
            node.addEventListener("keydown", (e) => {
                const buttons = Array.from(node.querySelectorAll(".sm-menu-item:not(:disabled)"));
                const i = buttons.indexOf(document.activeElement);
                if (e.key === "ArrowDown") { e.preventDefault(); (buttons[i + 1] || buttons[0]).focus(); }
                if (e.key === "ArrowUp") { e.preventDefault(); (buttons[i - 1] || buttons[buttons.length - 1]).focus(); }
                if (e.key === "Escape") { this.closeFloating(); anchor.focus(); }
            });
        }

        // Markers for a step: the notebook's one list picker (scimapUi.js) --
        // search, round marks, Select all and Clear selection, a drag across
        // rows, two or three columns for a long panel. It applies as it
        // changes, and a second press on the button closes it.
        chooseMarkers(anchor, all, chosen, done, onClose) {
            this.closeOwnFloating();
            window.ScimapUi.pickList(anchor, {
                title: "Markers", noun: "markers", multiple: true, items: all, value: chosen, allowEmpty: !chosen.length,
                onChange: (values) => done(all.filter((m) => values.includes(m))),
                onClose,
            });
        }

        /** The guided analysis is complete (Finish analysis): said once, with the way to its summary. */
        analysisComplete() {
            if (this.destroyed) return;
            const final = ((this.view.workflow || {}).final) || {};
            const found = (final.sentences || []).length;
            this.dialog((close) => [
                h("div.sm-dialog-head", null,
                    h("div", null, h("h1", null, "Analysis complete"),
                        h("p", null, "The guided analysis is finished.")),
                    iconButton("x", "Close", close)),
                h("div.sm-dialog-body", null,
                    h("p", null, found ? "The summary at the end lists what each step found, what it may mean "
                        + "and what to check next." : "The summary at the end says what each step found."),
                    h("p.sm-muted", null, "You can still change or add steps, or export the report.")),
                h("div.sm-dialog-foot", null,
                    button("Close", { onclick: close }),
                    button("See the summary", { kind: "primary", icon: "check", onclick: () => {
                        close();
                        const card = this.root.querySelector(".sm-wf-final");
                        if (card) card.scrollIntoView({ behavior: "smooth", block: "start" });
                    } })),
            ], { width: 440 });
        }

        dialog(content, options) {
            const o = options || {};
            // `dismissable: false`: only the dialog's own buttons close it (the
            // Guided or Custom question a new notebook opens on).
            const dismissable = o.dismissable !== false;
            const scrim = h("div.sm-scrim" + (dismissable ? "" : ".is-firm"));
            const box = h("div.sm-dialog", { role: o.alert ? "alertdialog" : "dialog", "aria-modal": "true",
                style: o.width ? { width: o.width + "px" } : null });
            // C8 (UX-R2-01): focus goes back to what opened the dialog, Tab
            // stays inside it, and its heading names it.
            const opener = document.activeElement;
            let closed = false;
            const close = () => {
                if (closed) return;
                closed = true;
                scrim.remove();
                document.removeEventListener("keydown", onKey, true);
                if (o.onClose) o.onClose();
                if (opener && opener.isConnected && typeof opener.focus === "function") opener.focus();
            };
            const focusable = () => Array.from(box.querySelectorAll(
                'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'))
                .filter((n) => !n.closest("[hidden]"));
            const onKey = (e) => {
                if (!box.isConnected) return;
                // A guide's card over this dialog has the keys.
                if (document.querySelector("dialog[open]")) return;
                // Only the topmost dialog answers.
                const all = this.root.querySelectorAll(".sm-dialog");
                if (all[all.length - 1] !== box) return;
                if (e.key === "Tab") {
                    const items = focusable();
                    if (!items.length) { e.preventDefault(); return; }
                    const first = items[0];
                    const last = items[items.length - 1];
                    const inside = box.contains(document.activeElement);
                    if (e.shiftKey && (document.activeElement === first || !inside)) { e.preventDefault(); last.focus(); }
                    else if (!e.shiftKey && (document.activeElement === last || !inside)) { e.preventDefault(); first.focus(); }
                    return;
                }
                if (e.key !== "Escape") return;
                e.stopPropagation();
                if (dismissable) close();
            };
            document.addEventListener("keydown", onKey, true);
            scrim.addEventListener("pointerdown", (e) => { if (e.target === scrim && dismissable) close(); });
            box.append(...content(close));
            const heading = box.querySelector("h1, h2, .sm-err-title");
            if (heading) {
                heading.id = heading.id || "sm-dialog-" + Math.random().toString(36).slice(2, 9);
                box.setAttribute("aria-labelledby", heading.id);
            }
            scrim.append(box);
            this.root.append(scrim);
            const focus = box.querySelector("[data-autofocus]") || box.querySelector("button, input");
            if (focus) focus.focus();
            return close;
        }

        // Notebook-style delete: at once, no question, and undoable. C8: the
        // server keeps the deleted step with the notebook, so Undo (Z, the
        // toast, or the notebook menu's "Restore a deleted step") lasts past
        // a reload. The result stays in the working file, so an undone step
        // comes back with its result.
        async deleteStep(cellId) {
            const cells = this.view.notebook.cells;
            const index = cells.findIndex((c) => c.id === cellId);
            const cell = cells[index];
            if (!cell || !Cells().canDelete(cell, this.ctx())) return;
            const answer = await this.op({ op: "remove_cell", id: cellId });
            if (!answer) return;
            if (this.selectedId === cellId) {
                const next = this.view.notebook.cells[Math.min(index, this.view.notebook.cells.length - 1)];
                this.select(next ? next.id : null);
                // The sidebar with it: a list one step shorter otherwise left it on whichever step came to lie there.
                if (next && this.follow) this.follow.goTo(next.id);
            }
            if (this.stagedId === cellId) this.stagedId = null;
            const name = window.ScimapFunction.toolOf(cell, this.tools).name || "Step";
            this.toast(name + " deleted.", { label: "Undo", ms: 9000, run: () => this.undoDelete(cellId) });
        }

        async undoDelete(cellId) {
            const kept = this.view.notebook.deleted || [];
            const last = cellId ? kept.find((d) => d.id === cellId) : kept[kept.length - 1];
            if (!last) return;
            const answer = await this.op({ op: "restore_deleted", id: last.id });
            if (answer) {
                this.select(last.id);
                if (this.follow) this.follow.goTo(last.id);
                this.toast(last.name + " restored.");
            }
        }

        // The step keyboard commands act on: the last one clicked.
        select(cellId) {
            if (this.selectedId && this.cellNodes.get(this.selectedId)) {
                this.cellNodes.get(this.selectedId).classList.remove("is-selected");
            }
            const changed = this.selectedId !== cellId;
            this.selectedId = cellId;
            const node = cellId ? this.cellNodes.get(cellId) : null;
            if (node) node.classList.add("is-selected");
            this.followStep(cellId, this.pressTarget);
            if (changed && this.assistant) this.assistant.pointedAt();
            if (changed) {
                // The top bar reports the selected step's data (the sidebar's summary too); the guided list marks its step.
                this.paintHeader();
                this.paintOverview();
                if (this.sidebar && window.ScimapWorkflow && window.ScimapWorkflow.active(this)) this.paintSidebar();
            }
        }

        // The sidebar's notebook overview (no plot chosen) shows the steps as
        // they are now.
        paintOverview() {
            if (this.inspector && window.ScimapViews && !window.ScimapViews.current()) {
                this.inspector.ctx = this.ctx();
                this.inspector.paint();
            }
        }

        // The open sidebar follows the step chosen: its first plot, or the
        // notebook's overview for a step without one.
        followStep(cellId, target) {
            const views = window.ScimapViews;
            // The notebook's scroll leads the sidebar now; a click on a plot pins it (scimapFollow.js).
            if (this.follow) return;
            if (!this.inspectorOpen || !views) return;
            const cur = views.selected();
            if (cur && cur.cellId === cellId) return;
            // A press on a plot picks that plot itself (scimapViews.js).
            if (target && target.closest && target.closest(".sm-view[data-panel]")) return;
            const first = cellId ? views.firstPanel(cellId) : null;
            views.select(first ? cellId : null, first || null);
            if (!first) this.paintOverview();
        }

        /** The cog's menu (owner, 2026-12-30): the notebook, the others on its data, and everything done with it as a whole. */
        notebookMenu(anchor) {
            if (this.floatingAnchor === anchor) { this.closeFloating(); return; }
            this.closeFloating();
            const nb = this.view.notebook;
            const go = (run) => () => { this.closeFloating(); run(); };
            const item = (cls, glyph, label, run, more) => h("button.sm-nbm-item" + cls, Object.assign({ type: "button", role: "menuitem", onclick: go(run) }, more),
                icon(glyph), h("span", null, label));
            const steps = (k) => k + (k === 1 ? " step" : " steps");
            // A row that opens in place; one at a time, so the menu stays short.
            const folds = [];
            const fold = (glyph, label, cls, count) => {
                const body = h("div.sm-nbm-list");
                const wrap = h("div.sm-nbm-fold", { inert: true }, h("div.sm-nbm-fold-in", null, body));
                const row = h("button" + (cls || ".sm-nbm-item") + ".is-fold", { type: "button", role: "menuitem", "aria-expanded": "false",
                    onclick: () => { const open = row.getAttribute("aria-expanded") !== "true"; folds.forEach((f) => f.set(f.row === row && open)); } },
                icon(glyph), h("span", null, label), count, h("span.sm-nbm-chev", null, icon("chevR", "sm")));
                folds.push({ row, set: (on) => {
                    row.setAttribute("aria-expanded", String(on));
                    wrap.classList.toggle("is-open", on);
                    wrap.toggleAttribute("inert", !on);
                } });
                return { row, wrap, body };
            };

            const total = h("span.sm-nbm-count");
            const others = fold("shelf", "Notebooks", null, total);
            const list = (rows) => {
                total.textContent = String(rows.length);
                others.body.replaceChildren(...rows.map((one) => {
                    const mine = one.id === nb.id;
                    return h("button.sm-nbm-item" + (mine ? ".is-current" : ""), { type: "button", role: "menuitem", "aria-current": mine ? "true" : null,
                        title: one.title, onclick: go(() => { if (!mine) this.goNotebook(one.id); }) },
                    icon("notebook"), h("span", null, one.title), h("span.sm-nbm-count", null, steps(mine ? nb.cells.length : one.steps)),
                    h("span.sm-nbm-tick", null, mine ? icon("check", "sm") : null));
                }));
            };
            list(this.notebooksHere || [{ id: nb.id, title: nb.title, steps: nb.cells.length }]);
            API.notebooks(nb.context.kind, nb.context.id).then((answer) => {
                this.notebooksHere = answer.notebooks;
                if (others.body.isConnected) list(answer.notebooks);
            }).catch(() => { others.body.append(h("p.sm-nbm-none", null, "The other notebooks could not be read.")); });

            const fresh = fold("plus", "New notebook", ".sm-nbm-btn");
            fresh.body.append(
                // `only=1`: this notebook's own project, never widened to its dataset (routes.notebook_page).
                item("", "database", "On this data", () => { window.location.href = this.base + "/notebook?" + nb.context.kind + "=" + encodeURIComponent(nb.context.id) + "&new=1&only=1"; }),
                // The data page, to choose or add data (owner, 2026-12-11).
                item("", "folderPlus", "On other data…", () => { window.location.href = this.base + "/notebook?new=1"; }));
            const ready = Boolean((this.view.working || {}).exists) && !this.setupOpen;
            const save = h("button.sm-nbm-btn.is-primary", { type: "button", role: "menuitem", disabled: ready ? null : true,
                title: ready ? "Keep the data, subsets included, among your files" : "Prepare the data first", onclick: go(() => this.saveDataDialog()) },
            icon("save"), h("span", null, "Save data…"));

            // C8: the lasting Undo of a delete.
            const gone = (nb.deleted || []).slice(-5).reverse();
            const back = gone.length ? fold("history", "Restore deleted steps", null, h("span.sm-nbm-count", null, String(gone.length))) : null;
            if (back) back.body.append(...gone.map((d) => item("", "undo", d.name, () => this.undoDelete(d.id))));

            // Where the notebook stands: its data and its last step.
            const last = nb.cells[nb.cells.length - 1];
            const at = [nb.context.name, last ? window.ScimapFunction.toolOf(last, this.tools).name : null].filter(Boolean).join(" \u00b7 ");
            const box = window.ScimapAssistant && this.assistant && !this.assistant.held ? window.ScimapAssistant.menuItem(this) : null;
            const node = h("div.sm-menu.sm-nbm", { role: "menu", "aria-label": "Notebook menu" },
                h("div.sm-nbm-head", null, h("span.sm-nbm-tile", null, icon("notebook")),
                    h("div", null, h("strong", { title: nb.title }, nb.title), h("small", { title: at }, at)),
                    h("span.sm-nbm-count", null, steps(nb.cells.length))),
                h("div.sm-nbm-part", null, others.row, others.wrap),
                h("div.sm-nbm-part", null, h("div.sm-nbm-two", null, fresh.row, save), fresh.wrap),
                h("div.sm-nbm-part.is-three", null,
                    item("", "rename", "Rename", () => { this.titleInput.focus(); this.titleInput.select(); }),
                    item("", "copy", "Duplicate", async () => {
                        try { this.goNotebook((await API.duplicate(nb.id)).notebook_id); } catch (err) { this.refusal(err); }
                    }),
                    item(".is-danger", "trash", "Delete", () => this.confirmDeleteNotebook(), { "aria-label": "Delete notebook" })),
                h("div.sm-nbm-part.is-files", null,
                    item("", "trayUp", "Import notebook", () => this.importFile(), { title: "Open a .scimap file" }),
                    item("", "trayDown", "Export notebook", () => this.exportDialog()),
                    item("", "folder", "Change results folder…", () => this.browseFolder(null, nb.results_dir)),
                    item("", "sliders", "Settings…", () => window.ScimapNotebookSettings.open(this), { "aria-label": "Notebook settings" })),
                back ? h("div.sm-nbm-part", null, back.row, back.wrap) : null,
                box ? h("div.sm-nbm-part", null, item(".is-quiet", box.icon, box.label, box.onSelect)) : null);
            this.place(node, anchor);
            // What opens in it never runs off the page.
            node.style.maxHeight = (window.innerHeight - node.getBoundingClientRect().top - 12) + "px";
            others.row.focus({ preventScroll: true });
            node.addEventListener("keydown", (e) => {
                if (e.key === "Escape") { e.preventDefault(); this.closeFloating(); anchor.focus(); return; }
                const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
                if (!step) return;
                e.preventDefault();
                const all = Array.from(node.querySelectorAll("button:not(:disabled)")).filter((b) => !b.closest("[inert]"));
                all[(all.indexOf(document.activeElement) + step + all.length) % all.length].focus();
            });
        }

        /** Owner D1 (mock-up M7): a new notebook on data another notebook
         *  works on copies it (the default) or shares it. Asked once. */
        dataChoice() {
            const nb = this.view.notebook;
            const c = nb.data_choice || {};
            const names = (c.notebooks || []).map((t) => "“" + t + "”").join(", ");
            let pick = "copy";
            const opts = [
                ["copy", "Make a copy of the data", "Results in " + (names || "the other notebook") + " stay as they are." +
                    (c.size ? " Uses up to " + bytes(c.size) + " more disk." : "")],
                ["same", "Use the same data", "Both notebooks share results; a change in one can change the other."],
            ];
            const list = h("div.sm-set-options", { role: "radiogroup", "aria-label": "Working file" });
            const paint = () => {
                list.replaceChildren(...opts.map(([id, title, sub]) => h("button.sm-set-option" + (pick === id ? ".is-on" : ""), {
                    type: "button", role: "radio", "aria-checked": String(pick === id), "data-choice": id,
                    onclick: () => { pick = id; paint(); } },
                h("span.sm-set-radio" + (pick === id ? ".is-on" : ""), { "aria-hidden": "true" }),
                h("span.sm-set-option-text", null, h("strong.sm-set-option-title", null, title),
                    h("span.sm-set-option-facts", null, sub)))));
            };
            paint();
            this.dialog((close) => [
                h("div.sm-dialog-head", null, h("div", null, h("h1", null, "New analysis"),
                    h("p", null, "This data already has a working file (used by " + (names || "another notebook") + ")."))),
                h("div.sm-dialog-body", null, list),
                h("div.sm-dialog-foot", null, button("Continue", { kind: "primary", onclick: async (e) => {
                    e.currentTarget.disabled = true;
                    try {
                        const answer = await API.chooseData(this.notebookId, pick);
                        close();
                        this.apply(answer.view);
                        if (this.askMode()) window.ScimapWorkflow.chooser(this);
                    } catch (err) {
                        e.currentTarget.disabled = false;
                        this.toast(err.message);
                    }
                } })),
            ], { width: 520, dismissable: false });
        }

        /** This notebook's own copy of a file it shares (BEGINNER-R4-03). */
        async ownCopy() {
            try {
                const answer = await API.ownCopy(this.notebookId);
                this.apply(answer.view);
                this.toast("This notebook now works on its own copy of the data.");
            } catch (err) {
                this.refusal(err);
            }
        }

        confirmDeleteNotebook() {
            // One dialog for every delete (scimapLibrary.js): its data too, and the other notebooks on it.
            const nb = this.view.notebook;
            window.ScimapLibrary.confirmDelete(this, nb, () => { window.location.href = this.base + "/notebooks"; });  // the Samples tab
        }

        importFile() {
            const input = h("input", { type: "file", accept: ".scimap,application/zip" });
            input.addEventListener("change", async () => {
                if (!input.files[0]) return;
                try {
                    const ctx = this.view.notebook.context;
                    const made = await API.importFile(input.files[0], ctx.kind, ctx.id);
                    this.goNotebook(made.notebook_id);
                } catch (err) {
                    this.refusal(err);
                }
            });
            input.click();
        }

        /** Save data: which of the notebook's data objects go among your files,
         *  and where; with the notebook itself in one of the export formats. */
        async saveDataDialog() {
            await this.flush();
            const nb = this.view.notebook;
            const data = this.view.data || [];
            const folder = nb.results_dir || "";
            const picks = new Map();
            const taken = new Set();
            data.forEach((d) => {
                const file = (d.path || "").split(/[\\/]/).pop() || (d.id + ".h5ad");
                // The step's id in an unsaved subset's file name is the notebook's own; two of one name keep it. The
                // working file is copied under a name of its own.
                const short = d.kind === "main" ? file.replace(/\.h5ad$/, "_copy.h5ad") : file.replace(/-c_[0-9a-f]{8}(?=\.h5ad$)/, "");
                const named = taken.has(short) ? file : short;
                taken.add(named);
                picks.set(d.id, { on: d.kind === "subset" && !d.saved && !d.missing,
                                  path: d.kind !== "main" && d.saved && d.path ? d.path
                                      : (folder ? folder.replace(/[\\/]$/, "") + "/" + named : named) });
            });
            let format = null;
            const rows = data.map((d) => {
                const pick = picks.get(d.id);
                const where = h("input.sm-input.is-mono.sm-save-where", { type: "text", value: pick.path, spellcheck: "false",
                    "aria-label": "Where to save " + d.name, hidden: !pick.on || null,
                    oninput: (e) => { pick.path = e.target.value; pick.replace = false; settle(); } });
                // A long path shows its end, the file's name, until it is typed in.
                const tail = () => { where.scrollLeft = where.scrollWidth; };
                where.addEventListener("blur", tail);
                setTimeout(tail, 60);
                const box = h("input.sm-check", { type: "checkbox", checked: pick.on || null, disabled: d.missing || null,
                    "aria-label": "Save " + d.name,
                    onchange: (e) => { pick.on = e.target.checked; where.hidden = !pick.on; if (pick.on) tail(); ready(); } });
                const state = d.missing ? "File missing" : d.kind === "main" ? "Saved · the working file"
                    : d.saved ? "Saved" : "Not saved";
                return h("div.sm-save-row", null, box,
                    h("span.sm-region-name", null, d.name),
                    h("span.sm-save-state", null, d.n_cells ? n(d.n_cells) + " cells" : ""),
                    h("span.sm-save-state" + (state === "Not saved" ? ".is-unsaved" : ""), null, state),
                    where);
            });
            const formats = [[null, "Not now", "", "Only the data."],
                ["ipynb", "Jupyter notebook", ".ipynb", "Rerun it in Jupyter with SCIMAP Pro."],
                ["py", "Python script", ".py", "Run it anywhere, a cluster included."],
                ["html", "Report", ".html", "The results in words, plots, tables and settings, to read or share."],
                ["scimap", "Plexora notebook", ".scimap", "Reopen it in Plexora, here or elsewhere."]];
            const grid = h("div.sm-formats", { role: "radiogroup", "aria-label": "The notebook" });
            const paint = () => {
                grid.innerHTML = "";
                formats.forEach(([id, name, ext, text]) => grid.append(h("button.sm-format", { type: "button", role: "radio",
                    "aria-checked": String(format === id), onclick: () => { format = id; paint(); ready(); } },
                h("strong", null, name + (ext ? " " : ""), ext ? h("code", null, ext) : null), h("span", null, text))));
            };
            paint();
            const message = h("p", { role: "alert", style: { color: "var(--sm-fail-ink)", fontSize: "12px" }, hidden: true });
            const save = button("Save", { kind: "primary", icon: "save", onclick: () => run() });
            const word = (text) => { save.lastChild.textContent = text; };
            const settle = () => { message.hidden = true; word("Save"); };
            // Nothing ticked and no file chosen: nothing to save.
            const ready = () => { save.disabled = !format && ![...picks.values()].some((p) => p.on); };
            ready();
            let run = null;
            this.dialog((close) => [
                h("div.sm-dialog-head", null,
                    h("div", null, h("h1", null, "Save data"),
                        h("p", null, "Subsets stay in the notebook's folder until you save them here.")),
                    iconButton("x", "Close", close)),
                h("div.sm-dialog-body", null,
                    h("div.sm-save-section", null, h("span.sm-section-label", null, "Data"), rows),
                    h("div.sm-save-section", null, h("span.sm-section-label", null, "The notebook"), grid),
                    message),
                h("div.sm-dialog-foot", null,
                    h("span.sm-foot-note", null, "A saved subset is read from where you save it from then on."),
                    button("Cancel", { onclick: close }),
                    ((run = async () => {
                        if (save.disabled) return;
                        const items = data.filter((d) => picks.get(d.id).on && picks.get(d.id).path.trim())
                            .map((d) => ({ data_id: d.id, path: picks.get(d.id).path.trim(), overwrite: Boolean(picks.get(d.id).replace) }));
                        settle();
                        save.disabled = true;
                        if (items.length) word("Saving…");
                        try {
                            if (items.length) {
                                const answer = await API.saveObjects(nb.id, items);
                                this.apply(answer.view || answer);
                                this.paintColumn();
                            }
                        } catch (err) {
                            save.disabled = false;
                            const there = err.detail && err.detail.reason === "exists" && picks.get(err.detail.data_id);
                            if (there) there.replace = true;
                            word(there ? "Replace" : "Save");
                            message.textContent = err.message + (there ? " Choose another name, or replace it." : "");
                            message.hidden = false;
                            return;
                        }
                        close();
                        if (format) {
                            const a = document.createElement("a");
                            a.href = API.exportUrl(nb.id, format, "workflow");
                            a.download = "";
                            document.body.appendChild(a);
                            a.click();
                            a.remove();
                        }
                        if (items.length) this.toast(items.length === 1 ? "Saved " + items[0].path.split(/[\\/]/).pop() : "Saved " + items.length + " files");
                    }), save)),
            ], { width: 640 });
        }

        /** On opening: data whose file is gone. One modal: locate it, rebuild
         *  a subset from its step, or take it out of the notebook. */
        async checkMissingData() {
            let missing = [];
            let answer = {};
            try { answer = await API.checkObjects(this.notebookId); missing = answer.missing || []; } catch (err) { return; }
            if ((answer.remade || []).length) {
                // Data no one saved is made again from how it was made (owner, 2026-12-05).
                this.toast("Making " + answer.remade.join(", ") + " again from " + (answer.remade.length === 1 ? "its step" : "their steps"));
                this.loadView().then(() => this.apply(this.view)).catch(() => null);
            }
            if (!missing.length) return;
            const nb = this.view.notebook;
            const rows = h("div");
            const paint = (close) => {
                rows.innerHTML = "";
                if (!missing.length) { close(); this.loadView().catch(() => null); return; }
                missing.forEach((m) => {
                    const path = h("input.sm-input.is-mono", { type: "text", value: m.path, spellcheck: "false",
                        "aria-label": "Where " + m.name + " is now" });
                    setTimeout(() => { path.scrollLeft = path.scrollWidth; }, 60); // the file's name, not the folders before it
                    const why = h("p", { style: { color: "var(--sm-fail-ink)", fontSize: "12px" }, hidden: true });
                    const done = () => { missing = missing.filter((x) => x.id !== m.id); paint(close); };
                    const fail = (err) => { why.textContent = err.message; why.hidden = false; };
                    rows.append(h("div.sm-missing-row", null,
                        h("div.sm-missing-text", null, h("strong", null, m.name),
                            m.n_cells ? h("span.sm-save-state", null, " · " + n(m.n_cells) + " cells") : null,
                            h("div", null, h("code", null, m.path))),
                        path,
                        button("Locate", { class: "sm-btn-sm", onclick: () => API.locateObject(nb.id, m.id, path.value.trim())
                            .then((a) => { this.apply(a.view || a); done(); }).catch(fail) }),
                        m.rebuild ? button("Rebuild", { class: "sm-btn-sm", onclick: () => API.rebuildObject(nb.id, m.id)
                            .then(() => done()).catch(fail) }) : null,
                        m.kind === "subset" ? button("Remove", { class: "sm-btn-sm", onclick: () => API.removeObject(nb.id, m.id)
                            .then((a) => { this.apply(a.view || a); done(); }).catch(fail) }) : null,
                        why));
                });
            };
            this.dialog((close) => {
                paint(close);
                return [
                    h("div.sm-dialog-head", null,
                        h("div", null, h("h1", null, missing.length === 1 ? "A data file is not available" : "Some data files are not available"),
                            h("p", null, (missing.length === 1 ? "It is" : "They are") + " not where the notebook left "
                                + (missing.length === 1 ? "it" : "them") + ", nor beside it. Point to where "
                                + (missing.length === 1 ? "it is" : "each is") + " now, rebuild a subset from its step, "
                                + "or remove it from the notebook.")),
                        iconButton("x", "Close", close)),
                    h("div.sm-dialog-body", null, rows),
                    h("div.sm-dialog-foot", null, h("span.sm-foot-note", null, "A step whose data is missing asks for it before it runs."),
                        button("Later", { onclick: close })),
                ];
            }, { width: 640 });
        }

        async exportDialog() {
            await this.flush();
            const nb = this.view.notebook;
            let format = "ipynb";
            let include = "workflow";
            let sizes = null;
            API.estimate(nb.id).then((a) => { sizes = a.sizes; paintChoices(); }).catch(() => null);
            const formats = [["ipynb", "Jupyter notebook", ".ipynb", "Rerun it in Jupyter with SCIMAP Pro."],
                ["py", "Python script", ".py", "Run it anywhere, a cluster included."],
                ["html", "Report", ".html", "The results in words, plots, tables and settings, to read or share."],
                ["scimap", "Plexora notebook", ".scimap", "Reopen it in Plexora, here or on another computer."]];
            const grid = h("div.sm-formats", { role: "radiogroup", "aria-label": "Format" });
            const choices = h("div");
            const paintFormats = () => {
                grid.innerHTML = "";
                formats.forEach(([id, name, ext, text]) => grid.append(h("button.sm-format", { type: "button", role: "radio",
                    "aria-checked": String(format === id), onclick: () => { format = id; paintFormats(); paintChoices(); } },
                h("strong", null, name + " ", h("code", null, ext)), h("span", null, text))));
            };
            const paintChoices = () => {
                choices.innerHTML = "";
                if (format !== "scimap") return;
                const options = [["workflow", "Workflow only", "Steps and settings. The person opening it needs the same data."],
                    ["results", "Workflow and results", "Adds the result columns. Contains per-cell labels."],
                    ["data", "Workflow, results and cell data", "Adds the working AnnData. Contains every cell's intensities and position."]];
                choices.append(h("span.sm-section-label", { style: { display: "block", marginBottom: "6px" } }, "What to include"),
                    h("div.sm-choices", { role: "radiogroup", "aria-label": "What to include" }, options.map(([id, title, text]) => {
                        const radio = h("input", { type: "radio", name: "sm_include", checked: include === id || null });
                        radio.addEventListener("change", () => { include = id; paintChoices(); });
                        return h("label" + (include === id ? ".is-on" : ""), null, radio,
                            h("span.sm-option-text", null, h("strong", null, title), h("span", null, text)),
                            h("span.sm-size", null, sizes ? bytes(sizes[id]) : ""));
                    })));
            };
            paintFormats();
            paintChoices();
            const done = nb.cells.filter((c) => Cells().shownRun(c)).length;
            this.dialog((close) => [
                h("div.sm-dialog-head", null,
                    h("div", null, h("h1", null, "Export “" + nb.title + "”"),
                        h("p", null, done + (done === 1 ? " completed step" : " completed steps") + " · every setting and seed goes with it")),
                    iconButton("x", "Close", close)),
                h("div.sm-dialog-body", null, grid, choices,
                    h("div.sm-two", null,
                        h("div", null, h("strong", null, "Always included"),
                            h("span", null, "Settings and seeds, annotation mappings, and the SCIMAP Pro version each step ran with.")),
                        h("div", null, h("strong", null, "Never included"),
                            h("span", null, "Images and masks, license keys, server addresses and passwords, paths on this computer.")))),
                h("div.sm-dialog-foot", null,
                    h("span.sm-foot-note", null, "Scripts read the cell table from a data folder beside them."),
                    button("Cancel", { onclick: close }),
                    button("Export", { kind: "primary", icon: "download", onclick: () => {
                        close();
                        const a = document.createElement("a");
                        a.href = API.exportUrl(nb.id, format, include);
                        a.download = "";
                        document.body.appendChild(a);
                        a.click();
                        a.remove();
                        if (format === "html") this.toast("Drawing the plots for the report. It downloads when they are done.");
                    } })),
            ], { width: 600 });
        }

        licenceDialog() {
            const lic = this.status.licence;
            const key = h("input.sm-input.is-mono", { placeholder: "BIOC-XXXX-XXXX-XXXX-XXXX", style: { flex: "1" }, "data-autofocus": "" });
            const message = h("p", { style: { color: "var(--sm-fail-ink)", fontSize: "12px" }, hidden: true });
            const fail = (err) => { message.textContent = err.message; message.hidden = false; };
            const succeed = (close, state) => {
                close();
                this.status.licence = state;
                this.toast(state.licensed ? "SCIMAP Pro is licensed on this computer." : "License added.");
                if (state.licensed) this.afterLicensed();
                else this.renderLicence();
            };
            const file = h("input", { type: "file", accept: ".bioc,.txt", hidden: true });
            this.dialog((close) => {
                file.addEventListener("change", async () => {
                    if (!file.files[0]) return;
                    try { succeed(close, (await API.installLicence(file.files[0])).licence); } catch (err) { fail(err); }
                });
                const connectBox = h("div.sm-option", null,
                    h("span.sm-option-text", null, h("strong", null, "Sign in with your BioCognia account"),
                        h("span", null, "Opens your browser; finds the seat your account holds.")),
                    button("Connect this computer", { kind: "primary", onclick: async () => {
                        try {
                            const started = await API.connect();
                            window.open(started.verify_url, "_blank", "noopener");
                            connectBox.replaceChildren(h("span.sm-option-text", null, h("strong", null, "Approve this code in your browser"),
                                h("span", null, "Waiting for the approval…")), h("span.sm-code-box", null, started.code));
                            const poll = async () => {
                                try {
                                    const answer = await API.connectPoll(started.code);
                                    if (answer.pending) setTimeout(poll, (answer.retry_after || started.interval) * 1000);
                                    else succeed(close, answer.license);
                                } catch (err) { fail(err); }
                            };
                            setTimeout(poll, started.interval * 1000);
                        } catch (err) { fail(err); }
                    } }));
                return [
                    h("div.sm-dialog-head", null,
                        h("div", null, h("h1", null, "Add a SCIMAP Pro license"),
                            h("p", null, "Any one works. SCIMAP unlocks at once; no restart.")),
                        iconButton("x", "Close", close)),
                    h("div.sm-dialog-body", null, connectBox,
                        h("div.sm-option", { style: { flexDirection: "column", alignItems: "stretch", gap: "6px" } },
                            h("strong", { style: { fontSize: "13px", color: "var(--sm-ink)" } }, "Paste a license key"),
                            h("div", { style: { display: "flex", gap: "8px" } }, key,
                                button("Activate", { onclick: async () => {
                                    try { succeed(close, (await API.activate(key.value)).licence); } catch (err) { fail(err); }
                                } })),
                            h("span.sm-form-help", null, "From your account's Licenses page or your seat email.")),
                        h("div.sm-option.is-dashed", null, icon("file"),
                            h("span.sm-option-text", null, h("strong", null, "Use a license file"),
                                h("span", null, "Offline: choose the .bioc file.")),
                            button("Choose file…", { onclick: () => file.click() }), file),
                        message),
                    h("div.sm-dialog-foot", null, icon("lock", "sm"),
                        h("span.sm-foot-note", null, "The license stays on this computer, never in notebooks, exports or logs."),
                        h("a.sm-btn-link", { href: lic.purchase_url, target: "_blank", rel: "noopener",
                            onclick: () => window.PlexoraPro?.tell?.("checkout") }, "Purchase license ↗")),
                ];
            }, { width: 520 });
        }

        startTrial() {
            window.PlexoraPro?.tell?.("checkout");
            window.open(this.status.licence.trial_url, "_blank", "noopener");
            this.licenceDialog();
        }

        async browseFolder(cellId, start) {
            const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
            if (!picker || typeof picker.pick !== "function") {
                this.toast("Type the folder's path into the field.");
                return;
            }
            const chosen = await picker.pick({ mode: "directory", title: "Where should the results go?", start: start || "" });
            if (!chosen) return;
            const path = typeof chosen === "string" ? chosen : (chosen.path || chosen[0]);
            if (path) this.setResultsDir(cellId, path);
        }

        async setResultsDir(cellId, path) {
            const answer = await this.op({ op: "set_results_dir", path });
            // Prepare's setup draws the folder from its own read of the data:
            // without this it kept showing the old one, as if the change was lost.
            const setup = this.setupView;
            if (answer && setup && setup.data && this.view && this.view.notebook) {
                setup.data.results_dir = this.view.notebook.results_dir;
                setup.plan = null;
                if (this.setupOpen && typeof setup.paintStage === "function") setup.paintStage();
            }
            if (answer && cellId) this.rerender(cellId);
        }

        /** A figure of the Figure Builder, on its own page. */
        figurePage(id) {
            return this.base.replace(/\/plugins\/scimap$/, "") + "/plugins/figure_builder/figure/" + encodeURIComponent(id);
        }

        async sendToFigure(anchor, cell, entry) {
            const root = this.base.replace(/\/plugins\/scimap$/, "") + "/plugins/figure_builder";
            let figures = [];
            try {
                const response = await fetch(root + "/api/figures");
                if (!response.ok) throw new Error("Figure Builder is not available.");
                figures = (await response.json()).figures || [];
            } catch (err) {
                this.toast("Figure Builder is not available here.");
                return;
            }
            const send = async (figureId, title) => {
                let picked = entry;
                if (!picked) {
                    const run = Cells().shownRun(cell);
                    const figs = run ? await this.figures(cell.id, run.run_id).catch(() => null) : null;
                    picked = ((figs && figs.figures) || []).find((f) => !f.error);
                }
                if (!picked) {
                    this.toast("This step has no figure to send.");
                    return;
                }
                let blob, name;
                try {
                    ({ blob, name } = await this.figureBlob(cell, picked, "png"));
                } catch (err) {
                    this.refusal(err, { cell: cell.id });
                    return;
                }
                const response = await fetch(root + "/api/figures/" + encodeURIComponent(figureId) + "/assets?filename=" + encodeURIComponent(name),
                    { method: "POST", body: blob });
                if (!response.ok) {
                    this.toast("Figure Builder refused the picture.");
                    return;
                }
                this.toast("Sent to " + title + ". It is in the figure's Assets.");
            };
            const items = [{ label: "Send the picture to a figure", heading: true }];
            figures.filter((f) => f.readable !== false).slice(0, 12).forEach((f) => items.push({ label: f.title, icon: "figure",
                onSelect: () => send(f.figure_id, f.title) }));
            items.push({ sep: true }, { label: "New figure", icon: "plus", onSelect: async () => {
                const response = await fetch(root + "/api/figures", { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ title: this.view.notebook.title }) });
                const made = await response.json();
                if (made.figure_id) send(made.figure_id, this.view.notebook.title);
            } });
            this.menu(anchor, items, { scroll: true });
        }


        toast(text, action) {
            if (this.toastNode) this.toastNode.remove();
            const node = h("div.sm-toast", { role: "status" }, h("span", null, text),
                action ? h("button.sm-toast-action", { type: "button", onclick: () => {
                    node.remove();
                    action.run();
                } }, action.label) : null);
            this.root.append(node);
            // Above the message box, never on it.
            const dock = this.root.querySelector(".sm-as-dock:not([hidden])");
            if (dock) node.style.bottom = Math.round(window.innerHeight - dock.getBoundingClientRect().top + 2) + "px";
            this.toastNode = node;
            clearTimeout(this.toastTimer);
            this.toastTimer = setTimeout(() => node.remove(), (action && action.ms) || 4200);
        }

        /** A dot on the ROIs button while ROIs drawn or changed are not saved (scimapRegionSheet.js keeps them). */
        markRois(host) {
            const at = (host || this.root).querySelector('.sm-tbtn[data-guide="tool:regions"]');
            if (!at || !window.ScimapRegionSheet) return;
            const on = window.ScimapRegionSheet.hasWork(this.notebookId);
            at.classList.toggle("is-unsaved", on);
            at.setAttribute("aria-label", on ? "ROIs, not saved yet" : "ROIs");
            if (!at.disabled) at.dataset.tooltip = on ? "ROIs not saved yet" : "Draw, import or choose the ROIs that label cells";
        }

        key(e) {
            if (this.setupOpen && this.setupView) {
                this.setupView.key(e);
                return;
            }
            if (!this.view || !this.sidebar) return;
            // A popover's keys are its own (scimapUi.js: arrows, Space, Undo).
            if (e.target && e.target.closest && e.target.closest(".sm-ui-pop")) return;
            // A sheet over the notebook (View data, Regions, the builder) owns
            // the keyboard: D D must not delete a step nobody can see.
            if (window.ScimapSheet && window.ScimapSheet.current) return;
            const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || "") ||
                Boolean(e.target && e.target.isContentEditable);
            const plain = !typing && !e.metaKey && !e.ctrlKey && !e.altKey;
            // ] the plot sidebar, [ the tools, 1-4 the selected plot's views.
            // Inside the embedding [ and ] size its brush, so they stay there.
            const inEmbed = Boolean(e.target && e.target.closest && e.target.closest(".sm-emb"));
            if (plain && !inEmbed && e.key === "]") { e.preventDefault(); this.toggleInspector(); return; }
            if (plain && !inEmbed && e.key === "[") { e.preventDefault(); this.toggleSidebar(); return; }
            if (plain && /^[1-4]$/.test(e.key) && window.ScimapViews && window.ScimapViews.nth(Number(e.key) - 1)) {
                e.preventDefault();
                return;
            }
            // Escape lets go of a pinned plot first; the sidebar follows the step in view again.
            if (e.key === "Escape" && !typing && this.follow && this.follow.pin &&
                !document.querySelector(".sm-menu, .sm-vpick, .sm-ui-pop, .sm-dialog")) {
                this.follow.unpin();
                return;
            }
            if (e.key === "Escape" && this.inspectorOpen && this.bodyNode && this.bodyNode.classList.contains("is-narrow") &&
                !document.querySelector(".sm-menu, .sm-vpick, .sm-ui-pop, .sm-dialog")) {
                this.closeInspector();
                return;
            }
            if (e.key === "/" && !typing && !e.metaKey && !e.ctrlKey) {
                e.preventDefault();
                if (this.collapsed) this.toggleSidebar();
                if (this.searchInput) this.searchInput.focus();
                return;
            }
            // Jupyter's command mode: D D deletes the selected step, Z undoes.
            if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && (e.key === "d" || e.key === "D")) {
                const now = Date.now();
                if (this.selectedId && this.lastD && now - this.lastD < 700) {
                    e.preventDefault();
                    this.lastD = 0;
                    this.deleteStep(this.selectedId);
                } else {
                    this.lastD = now;
                }
                return;
            }
            if (!typing && !e.metaKey && !e.ctrlKey && !e.altKey && (e.key === "z" || e.key === "Z") && (this.view.notebook.deleted || []).length) {
                e.preventDefault();
                this.undoDelete();
                return;
            }
            if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
                const node = e.target && e.target.closest && e.target.closest("[data-cell]");
                const cells = this.view.notebook.cells;
                const target = node ? cells.find((c) => c.id === node.dataset.cell)
                    : cells.slice().reverse().find((c) => c.state === "idle");
                if (target) {
                    e.preventDefault();
                    this.run(target.id);
                }
            }
        }
    }

    function boot() {
        const root = document.getElementById("sm_workspace");
        if (!root || root.dataset.booted === "1") return null;
        root.dataset.booted = "1";
        const workspace = new Workspace(root);
        workspace.boot();
        window.__scimap = workspace;
        // Legends' colour pickers save through here (scimapEmbed.js, scimapFigures.js).
        window.ScimapColors = { save: (column, category, color, node) => workspace.saveColor(column, category, color, node) };
        return workspace;
    }

    return { boot, Workspace };
})();

if (typeof PlexoraPage !== "undefined") {
    PlexoraPage.register(() => {
        const workspace = window.ScimapWorkspace.boot();
        if (!workspace) return null;
        const working = (open) => { if (window.PlexoraTelemetry) window.PlexoraTelemetry.working(open); };
        working(true);
        return () => {
            working(false);
            workspace.destroy();
        };
    });
} else if (typeof document !== "undefined") {
    document.addEventListener("DOMContentLoaded", () => window.ScimapWorkspace.boot());
}
