/* Segment & Quantify: the card in the sidebar and the page over the image.
 *
 * The card lists the steps; clicking one opens its page on the right of the
 * image (ctx.view.dock top-right, with a band reserved so core's own
 * controls step clear). Previews are pictures drawn by this plugin's
 * overlay in image coordinates: core's viewer has one label layer and it is
 * the project's mask.
 *
 * The draft -- model, channels, settings, previews -- is kept per project in
 * localStorage, so leaving and coming back finds it as it was.
 */
(function () {
    "use strict";
    // Dismissed once, gone on this browser: the machine does not grow a GPU.
    const NO_GPU_KEY = "segquant.noGpuNoticeDismissed";
    // Set up on this machine, as last seen: the tour's setup step is passed over before the tool has asked.
    const READY_KEY = "segquant.setupReady";

    const POLL_MS = 1000;

    class SegquantSidebarController {
        constructor(ctx) {
            this.ctx = ctx;
            this.api = window.SegquantApi(ctx);
            this.pages = window.SegquantPages;
            this.modelsWindow = new window.SegquantModels(this);
            this.grid = new window.SegquantGrid(this);
            this.edit = new window.SegquantEdit(this);   // Review: correct the masks, Revert
            this.train = new window.SegquantTrain(this); // Fine-tune model: boxes, corrections, training
            this.state = {
                step: "model", folded: false,
                status: null, project: null, models: [],
                modelId: null, channels: [], groupsEdit: null, roles: {}, rows: [], channelsEdited: false,
                target: null, cellExpansion: null, params: {}, settingsOpen: false,
                previews: [], show: "cells,nuclei", previewing: false, previewError: null, focus: null,
                modelPixelSize: null, optimise: null,
                measure: { features: [], percentiles: false },
                folder: "", outputs: null, ifExists: "keep", scope: "image", fileName: "", nameError: null, batch: null,
                job: null, starting: false, used: null, using: false, useError: null,
                // Measure a mask: the masks chosen, and what is wrong with each.
                maskPath: "", nucleiPath: "", maskProblem: null, nucleiProblem: null, checkingMask: false, measureError: null,
            };
            this.images = new Map();
            this.timer = null;
            this.storageKey = `plexora:segquant:${ctx.datasource}`;
        }

        // -- lifecycle -----------------------------------------------------------

        async setup() {
            this.panel = document.getElementById("sq_panel");
            this.bindPanel();
            this.page = document.createElement("aside");
            this.page.className = "sq-page";
            this.page.setAttribute("data-viewer-furniture", "");
            this.page.setAttribute("aria-label", "Segment & Quantify");
            this.tab = document.createElement("button");
            this.tab.type = "button";
            this.tab.className = "sq-page-tab";
            this.tab.title = "Open the step page";
            this.tab.innerHTML = '<span class="fas fa-chevron-left" aria-hidden="true"></span> Segment &amp; Quantify';
            this.tab.addEventListener("click", () => this.fold(false));
            this.dock();
            this.overlay = this.ctx.layers?.addOverlay?.({ id: "previews", kind: "shapes", draw: (opts) => this.drawOverlay(opts) });
            this.onKey = (event) => this.key(event);
            document.addEventListener("keydown", this.onKey);
            this.ctx.onCleanup?.(() => this.teardown());
            this.restore();
            this.render();
            this.loadImages();
            this.watchStrip();
            this.loaded = this.checkSetup();
            await this.loaded;
            await this.resumeJob();
            await this.resumeBatch();
        }

        // -- moving through the dataset -----------------------------------------------
        //
        // The dataset strip (core's datasetStrip.js) keeps clear of anything marked
        // data-viewer-furniture, which would squeeze it beside this page. While it
        // is open the page steps back instead: unmarked, blurred and dimmed, and
        // marked again when the strip goes.

        watchStrip() {
            const wrapper = document.getElementById("openseadragon_wrapper");
            if (!wrapper || this.stripObserver) return;
            const behind = (on) => {
                if (!this.page) return;
                if (on) this.page.removeAttribute("data-viewer-furniture");
                else this.page.setAttribute("data-viewer-furniture", "");
                this.page.classList.toggle("is-behind", on);
            };
            // Before the strip measures what it must avoid.
            this.onStripPress = (event) => {
                if (event.target?.closest?.(".dataset-nav-count")) behind(true);
            };
            document.addEventListener("click", this.onStripPress, true);
            this.stripObserver = new MutationObserver(() => behind(Boolean(wrapper.querySelector(":scope > .dataset-nav-strip"))));
            this.stripObserver.observe(wrapper, { childList: true });
        }

        /** What travels to the next image: how the run is set up, not what was
         *  seen on this one (previews, the region, the file name stay behind). */
        captureCarryState() {
            const s = this.state;
            return {
                step: s.step, folded: s.folded, modelId: s.modelId, channels: s.channels, groupsEdit: s.groupsEdit,
                channelsEdited: s.channelsEdited, target: s.target, cellExpansion: s.cellExpansion,
                params: s.params, paramsByModel: s.paramsByModel, modelPixelSize: s.modelPixelSize,
                measure: s.measure, show: s.show, scope: s.scope, folder: s.folder, ifExists: s.ifExists,
            };
        }

        async applyCarryState(carried) {
            if (!carried) return { skipped: [] };
            await this.loaded;
            const s = this.state;
            const skipped = [];
            for (const key of ["step", "folded", "modelId", "target", "cellExpansion", "params", "paramsByModel",
                "modelPixelSize", "measure", "show", "scope", "folder", "ifExists"]) {
                if (carried[key] !== undefined) s[key] = carried[key];
            }
            if (s.scope === "dataset" && !s.project?.dataset) s.scope = "image";
            if (carried.channelsEdited) {
                const here = new Set(s.project?.channels || []);
                const missing = [...new Set((carried.channels || []).flat())].filter((c) => !here.has(c));
                if (missing.length) {
                    skipped.push(`Segment & Quantify: this image has no ${missing.join(", ")} channel; its own channels are kept`);
                } else {
                    s.channels = carried.channels;
                    s.groupsEdit = carried.groupsEdit;
                    s.channelsEdited = true;
                }
            }
            s.optimise = null;
            s.optimiseApplied = null;
            this.save();
            this.refreshOutputs();
            this.render();
            this.loadImages();
            return { skipped };
        }

        dock() {
            if (this.undock) return;
            const view = this.ctx.view;
            // Docked, not in a reserved band: a band moves every corner dock,
            // this page included, off the edge it belongs on.
            this.undock = view?.dock?.(this.page, { corner: "top-right", order: 5 }) || null;
            if (!this.undock) {
                document.getElementById("openseadragon_wrapper")?.appendChild(this.page);
                this.undock = () => this.page.remove();
            }
            this.page.appendChild(this.tab);
        }

        teardown() {
            if (this.setupTimer) clearTimeout(this.setupTimer);
            this.setupTimer = null;
            document.removeEventListener("keydown", this.onKey);
            if (this.onStripPress) document.removeEventListener("click", this.onStripPress, true);
            this.stripObserver?.disconnect();
            this.stripObserver = null;
            clearTimeout(this.timer);
            clearTimeout(this.batchTimer);
            this.modelsWindow.close();
            this.grid.close();
            this.edit.teardown();
            this.train.teardown();
            this.undock?.();
            this.overlay?.remove?.();
            this.undock = null;
        }

        onShow() {
            this.shown = true;
            if (this.page) this.page.hidden = false;
            this.overlay?.setVisible?.(true);
            this.edit.onShow();
            this.train.onShow();
        }

        onHide() {
            this.shown = false;
            if (this.page) this.page.hidden = true;
            this.overlay?.setVisible?.(false);
            this.edit.onHide();
            this.train.onHide();
        }

        onVisibilityChange(on) {
            this.overlay?.setVisible?.(on);
            if (this.page) this.page.hidden = !on;
        }

        // -- draft -----------------------------------------------------------------

        save() {
            const s = this.state;
            const draft = {
                step: s.step, modelId: s.modelId, channels: s.channels, groupsEdit: s.groupsEdit,
                channelsEdited: s.channelsEdited, target: s.target, cellExpansion: s.cellExpansion,
                params: s.params, paramsByModel: s.paramsByModel, previews: s.previews, show: s.show, measure: s.measure,
                modelPixelSize: s.modelPixelSize,
                folder: s.folder, ifExists: s.ifExists, jobId: s.job?.id || null, used: s.used,
                scope: s.scope, fileName: s.fileName, batchId: s.batch?.id || null,
                maskPath: s.maskPath, nucleiPath: s.nucleiPath,
            };
            try { localStorage.setItem(this.storageKey, JSON.stringify(draft)); } catch (_) { /* full or off */ }
        }

        restore() {
            let draft = null;
            try { draft = JSON.parse(localStorage.getItem(this.storageKey) || "null"); } catch (_) { draft = null; }
            if (!draft) return;
            const s = this.state;
            for (const key of ["step", "modelId", "channels", "groupsEdit", "channelsEdited", "target",
                "cellExpansion", "params", "paramsByModel", "previews", "show", "measure", "folder", "ifExists", "used",
                "modelPixelSize", "scope", "fileName", "maskPath", "nucleiPath"]) {
                if (draft[key] !== undefined && draft[key] !== null) s[key] = draft[key];
            }
            s.restoredJobId = draft.jobId || null;
            s.restoredBatchId = draft.batchId || null;
            if (!this.pages.STEPS.includes(s.step) && s.step !== "measure") s.step = "model";
        }

        // -- loading -----------------------------------------------------------------

        async checkSetup() {
            try {
                this.state.status = await this.api.status();
            } catch (error) {
                this.state.status = { ready: false, error: error.message };
            }
            try { localStorage.setItem(READY_KEY, this.state.status?.ready ? "1" : "0"); } catch (_) { /* private mode */ }
            try {
                this.state.project = await this.api.project();
            } catch (error) {
                this.state.project = { problems: [{ kind: "no-image", text: error.message }], channels: [] };
            }
            this.state.outputs = this.state.project?.outputs || null;
            if (!this.state.maskPath && this.state.project?.mask) this.state.maskPath = this.state.project.mask;
            if (this.state.maskPath) this.checkMask("cells");
            this.loadDatasetMasks();
            if (this.state.nucleiPath) this.checkMask("nuclei");
            this.render();
            if (this.state.status?.setup?.state === "running") this.watchSetup();
            if (this.state.status?.ready) {
                await this.loadModels(false);
                this.refreshOutputs();
            }
        }

        async loadModels(refresh) {
            try {
                this.state.models = (await this.api.models(refresh)).models || [];
            } catch (error) {
                this.state.status = { ...(this.state.status || {}), ready: false, error: error.message };
            }
            const s = this.state;
            const ids = s.models.map((m) => m.id);
            if (!s.modelId || !ids.includes(s.modelId)) {
                s.modelId = ids.includes("instanseg-fluorescence") ? "instanseg-fluorescence" : (s.models.find((m) => m.installed)?.id || ids[0] || null);
                s.target = null; s.params = {};
            }
            this.applyModelDefaults();
            this.render();
            this.modelsWindow.draw();
            if (!s.channels.length || !s.channelsEdited) await this.recommend(false);
        }

        applyModelDefaults() {
            const model = this.model();
            if (!model) return;
            const target = (model.segmentSettings || []).find((p) => p.name === "target");
            const choices = target?.choices || [];
            if (!this.state.target || (choices.length && !choices.includes(this.state.target))) {
                this.state.target = target?.default || choices[choices.length - 1] || "auto";
            }
        }

        async recommend(reset) {
            const s = this.state;
            if (!s.status?.ready || !s.modelId) return;
            if (reset) { s.channelsEdited = false; s.groupsEdit = null; }
            s.recGroups = null;
            s.recommending = true;
            this.render();
            try {
                const result = await this.api.recommend(s.modelId);
                s.rows = result.rows || [];
                s.roles = {};
                for (const row of s.rows) {
                    if (row.selected || row.role) s.roles[row.channel] = row.compartment || row.role || "";
                }
                // A model that declares its inputs gets them grouped by SCIMAP Pro.
                s.recGroups = Array.isArray(result.groups) ? result.groups.map((g) => [].concat(g)) : null;
                if (!s.channelsEdited) {
                    s.channels = (result.channels || []).flat();
                }
            } catch (error) {
                if (this.licenceRefused(error)) return;
                if (error.kind !== "Superseded") s.previewError = error.message;
            } finally {
                s.recommending = false;
                this.render();
            }
        }

        refreshOutputs() {
            const s = this.state;
            const measuring = s.step === "measure";
            const name = s.scope === "dataset" ? null : s.fileName || null;
            this.api.outputs(s.folder, name, measuring).then((out) => { s.outputs = out; s.nameError = null; this.render(); })
                .catch((error) => {
                    if (name) { s.nameError = error.message; this.render(); return; }
                    s.outputs = null; s.previewError = error.message; this.render();
                });
        }

        // -- the model's values -----------------------------------------------------------

        model() {
            return (this.state.models || []).find((m) => m.id === this.state.modelId) || null;
        }

        values() {
            const model = this.model();
            const out = { target: this.state.target };
            for (const p of model?.params || []) out[p.name] = this.state.params[p.name] ?? p.default;
            return out;
        }

        /** For a model that declares its inputs: the channels on each. */
        groups() {
            const s = this.state;
            const roles = this.model()?.channels?.roles;
            if (!Array.isArray(roles)) return [];
            if (s.groupsEdit && s.groupsEdit.length === roles.length) return s.groupsEdit;
            if (s.recGroups && s.recGroups.length === roles.length) return s.recGroups;
            // No groups from SCIMAP Pro (a model whose registry entry declares
            // no inputs): the nuclear stain first, everything else on the last.
            const chosen = s.channels || [];
            const role = (n) => (s.rows.find((r) => r.channel === n) || {}).role || "";
            return roles.map((r, i) => {
                if (r === "nuclear") return chosen.filter((n) => role(n) === "nuclear");
                if (i === roles.length - 1) return chosen.filter((n) => role(n) !== "nuclear");
                return chosen.filter((n) => role(n) === r);
            });
        }

        channelsArgument() {
            const roles = this.model()?.channels?.roles;
            if (Array.isArray(roles)) {
                return this.groups().map((g) => (g.length === 1 ? g[0] : g));
            }
            return this.state.channels.length ? this.state.channels : "auto";
        }

        settingsBody() {
            const s = this.state;
            const params = {};
            for (const [key, value] of Object.entries(s.params)) {
                if (value !== null && value !== undefined) params[key] = value;
            }
            const grow = s.target === "nuclei" || (s.target === "auto" && (this.model()?.targets || []).join() === "nuclei");
            return {
                model: s.modelId,
                target: s.target,
                channels: this.channelsArgument(),
                modelParams: params,
                cellExpansion: grow ? s.cellExpansion : null,
                // Only when set, so previews made before it existed stay current.
                ...(s.modelPixelSize ? { modelPixelSize: s.modelPixelSize } : {}),
            };
        }

        previewKeySettings() {
            return JSON.stringify(this.settingsBody());
        }

        // -- edits -------------------------------------------------------------------------

        set(values) {
            Object.assign(this.state, values);
            this.save();
            this.render();
            this.overlay?.invalidate?.();
        }

        setParam(name, value) {
            const param = (this.model()?.params || []).find((p) => p.name === name);
            const params = { ...this.state.params };
            if (param && value === param.default) delete params[name];
            else params[name] = value;
            this.set({ params });
        }

        resetParams() { this.set({ params: {} }); }

        // The settings of a model that is not the one in use (Manage models).
        paramsOf(id) { return id === this.state.modelId ? this.state.params : (this.state.paramsByModel?.[id] || {}); }
        setParamOf(id, name, value) {
            if (id === this.state.modelId) return this.setParam(name, value);
            const model = (this.state.models || []).find((m) => m.id === id);
            const param = (model?.params || []).find((p) => p.name === name);
            const params = { ...this.paramsOf(id) };
            if (param && value === param.default) delete params[name];
            else params[name] = value;
            this.state.paramsByModel = { ...(this.state.paramsByModel || {}), [id]: params };
            this.save();
        }
        resetParamsOf(id) {
            if (id === this.state.modelId) return this.resetParams();
            this.state.paramsByModel = { ...(this.state.paramsByModel || {}), [id]: {} };
            this.save();
        }

        editGroup(index, list) {
            const groups = this.groups().map((g) => g.slice());
            groups[index] = list;
            this.set({ groupsEdit: groups, channelsEdited: true, channels: groups.flat() });
        }

        chooseModel(id) {
            const model = (this.state.models || []).find((m) => m.id === id);
            if (model && !model.installed) {
                this.openModels(id);
                this.render();
                return;
            }
            // Each model keeps its own settings: switching back finds them as they were.
            const kept = { ...(this.state.paramsByModel || {}) };
            if (this.state.modelId) kept[this.state.modelId] = this.state.params;
            this.state.paramsByModel = kept;
            this.state.modelId = id;
            this.state.target = null;
            this.state.params = { ...(kept[id] || {}) };
            this.state.groupsEdit = null;
            this.applyModelDefaults();
            this.save();
            this.render();
            if (!this.state.channelsEdited) this.recommend(false);
        }

        openModels(id = null, tab = null) { this.modelsWindow.open(id, tab); }

        // -- SCIMAP Pro's license and Set up segmentation ----------------------------

        licenceDialog() {
            window.SegquantLicence.open(this, { onDone: () => this.checkSetup() });
        }

        startTrial() {
            const url = this.state.status?.licence?.trial_url;
            if (url) {
                window.PlexoraPro?.tell?.("checkout");
                window.open(url, "_blank", "noopener");
            }
            this.licenceDialog();
        }

        /** A refusal for want of a license (402): show the license card. */
        licenceRefused(error) {
            if (error?.status !== 402) return false;
            if (error.data?.licence && this.state.status) this.state.status.licence = error.data.licence;
            this.state.step = "model";
            this.render();
            return true;
        }

        async startSetup() {
            try {
                const answer = await this.api.startSetup();
                this.state.status = { ...(this.state.status || {}), setup: answer.setup };
            } catch (error) {
                if (this.licenceRefused(error)) return;
                this.state.status = { ...(this.state.status || {}), error: error.message };
            }
            this.render();
            this.watchSetup();
        }

        async cancelSetup() {
            try { await this.api.cancelSetup(); } catch (_) { /* the next poll shows it */ }
        }

        watchSetup() {
            if (this.setupTimer) return;
            const tick = async () => {
                this.setupTimer = null;
                if (this.destroyed) return;
                let job = null;
                try { job = (await this.api.setup()).setup; } catch (_) { job = this.state.status?.setup || null; }
                if (this.state.status) this.state.status.setup = job;
                if (job && job.state === "running") {
                    this.render();
                    this.setupTimer = setTimeout(tick, 1000);
                } else {
                    await this.checkSetup();  // installed, licence readable, models listed
                }
            };
            this.setupTimer = setTimeout(tick, 1000);
        }

        toggleFeature(id, on) {
            const features = new Set(this.state.measure.features);
            if (on) features.add(id); else features.delete(id);
            this.setMeasure({ features: [...features] });
        }

        setMeasure(values) { this.set({ measure: { ...this.state.measure, ...values } }); }

        setFolder(folder) {
            this.state.folder = folder;
            this.save();
            this.refreshOutputs();
        }

        /** The save folder, from Plexora's own file explorer. */
        async chooseFolder() {
            const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
            if (!picker || typeof picker.pick !== "function") return;
            const chosen = await picker.pick({
                accept: { directories: true }, select: "one", windowId: "segquant-save",
                start: this.state.folder || this.state.outputs?.folder || "",
                title: "Save to", description: "The masks and the cell table are written to this folder.",
                primary: "Use this folder",
            });
            const path = chosen ? (typeof chosen === "string" ? chosen : chosen.path || chosen[0]) : null;
            if (path) this.setFolder(path);
        }

        /** The files' name (without endings); empty means the image's own. */
        setName(raw) {
            const s = this.state;
            const name = String(raw ?? "").trim();
            s.editName = false;
            s.fileName = name === (s.outputs?.defaultStem || "") ? "" : name;
            s.nameError = null;
            this.save();
            this.refreshOutputs();
            this.render();
        }

        setScope(scope) {
            this.state.scope = scope === "dataset" ? "dataset" : "image";
            this.save();
            this.refreshOutputs();
            this.loadDatasetMasks();
            this.render();
        }

        /** Measure on the whole dataset: which images have a mask of their own. */
        async loadDatasetMasks() {
            const s = this.state;
            if (s.step !== "measure" || s.scope !== "dataset" || !s.project?.dataset) return;
            s.datasetMasks = null;
            try {
                s.datasetMasks = (await this.api.datasetMasks())?.images || [];
            } catch (error) {
                s.datasetMasks = [];
                s.measureError = error.message;
            }
            this.render();
        }

        setShow(show) {
            this.state.show = show;
            this.images.clear();
            this.save();
            this.render();
            this.loadImages();
        }

        // -- steps and the page ----------------------------------------------------------------

        go(step) {
            if (!this.pages.STEPS.includes(step) && step !== "measure") return;
            if (this.train?.open) this.train.close();
            const was = this.state.step;
            this.state.step = step;
            this.state.folded = false;
            // The Run page lists masks and a table, the Measure page the table alone.
            if (step === "run" || step === "measure" || was === "measure") this.refreshOutputs();
            if (step === "measure") this.loadDatasetMasks();
            this.save();
            this.render();
            // The previews are drawn on every step but Review and Measure.
            this.overlay?.invalidate?.();
            // Corrections are on while Review shows (segquantEdit.js), off elsewhere.
            this.edit?.sync();
        }

        move(delta) {
            const steps = this.pages.STEPS;
            const next = steps[steps.indexOf(this.state.step) + delta];
            if (next) this.go(next);
        }

        /** Pixel size typed on the page: core's /set_pixel_size (as the scale
         *  bar's calibration does), then the scale bar and this page re-read it. */
        async setPixelSize(raw) {
            const st = this.state;
            const text = String(raw ?? "").trim();
            st.editPixel = false;
            if (text === "") { this.render(); return; }
            const value = Number(text);
            if (!(value > 0)) { st.pixelError = "Enter a positive number, like 0.325."; st.editPixel = true; this.render(); return; }
            st.pixelError = null;
            const url = (path) => (window.plexoraUrl ? window.plexoraUrl(path) : `/${path}`);
            try {
                const response = await fetch(url("set_pixel_size"), { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ datasource: this.ctx.datasource, value }) });
                const body = await response.json().catch(() => ({}));
                if (!response.ok || !body.success) throw new Error(body.error || `HTTP ${response.status}`);
                const meta = await fetch(url("get_ome_metadata") + "?" + new URLSearchParams({ datasource: this.ctx.datasource }))
                    .then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
                // The scale bar and its calibration control take the new value as they do after their own edit.
                const calibration = window.__plexora?.scaleCalibration;
                calibration?.viewer?.applyPixelSize?.(meta || {});
                calibration?.render?.(meta || {});
                st.project = await this.api.project();
                st.outputs = st.project?.outputs || st.outputs;
            } catch (error) {
                st.pixelError = `Not saved: ${error.message}`;
                st.editPixel = true;
            }
            this.render();
        }

        fold(folded) {
            this.state.folded = folded;
            this.render();
        }

        key(event) {
            if (event.metaKey || event.ctrlKey || event.altKey) return;
            if (window.PlexoraShortcuts?.isTyping?.()) return;
            if (window.PlexoraToolLoader?.activeTool && window.PlexoraToolLoader.activeTool() !== "segquant") return;
            if (event.key === "[") { this.move(-1); event.preventDefault(); }
            else if (event.key === "]") { this.move(1); event.preventDefault(); }
        }

        bindPanel() {
            if (!this.panel) return;
            this.panel.querySelectorAll("[data-step]").forEach((button) => {
                button.addEventListener("click", () => this.go(button.dataset.step));
            });
            this.panel.querySelectorAll("[data-step-move]").forEach((button) => {
                button.addEventListener("click", () => this.move(Number(button.dataset.stepMove)));
            });
            this.panel.querySelector("#sq_nogpu_x")?.addEventListener("click", () => {
                try { localStorage.setItem(NO_GPU_KEY, "1"); } catch (_) { /* private mode: hidden until reload */ }
                this.noGpuDismissed = true;
                this.renderPanel();
            });
            this.panel.querySelector("#sq_setup_open")?.addEventListener("click", () => {
                this.state.step = "model";
                this.fold(false);
                this.render();
            });
        }

        renderPanel() {
            if (!this.panel) return;
            const s = this.state;
            const steps = this.pages.STEPS;
            const at = steps.indexOf(s.step);
            const model = this.model();
            const done = {
                model: Boolean(model?.installed),
                preview: s.previews.some((p) => p.settingsJson === this.previewKeySettings()),
                run: s.job?.state === "done",
                review: Boolean(s.used && s.used === s.job?.id),
            };
            const subs = {
                model: model ? `${(model.title || model.id).split(" (")[0]} · ${s.channels.length} channel${s.channels.length === 1 ? "" : "s"}` : (s.status?.ready ? "Choose a model" : "Not set up"),
                preview: s.previews.length ? `${s.previews.length} patch${s.previews.length > 1 ? "es" : ""}${done.preview ? "" : " · out of date"}` : "Not yet",
                run: s.batch && !s.batch.finished
                    ? `Dataset · ${(s.batch.runs || []).filter((r) => ["done", "failed", "cancelled", "interrupted"].includes(r.state)).length} of ${(s.batch.runs || []).length}`
                    : s.scope === "dataset" && s.project?.dataset && !(s.job && !["done", "failed", "cancelled", "interrupted"].includes(s.job.state)) ? "Whole dataset"
                    : s.job && !["done", "failed", "cancelled", "interrupted"].includes(s.job.state)
                    ? `Running · ${Math.round(100 * (s.job.progress?.fraction || 0))}%`
                    : (s.job?.state === "failed" ? "Failed" : s.job?.state === "done" ? "Done" : "This image"),
                review: s.job?.state === "done" ? `${this.pages.fmtCount(s.job.files?.cells_count)} cells` : "After the run",
            };
            this.panel.querySelectorAll(".sq-step").forEach((button) => {
                const step = button.dataset.step;
                button.classList.toggle("is-current", step === s.step);
                button.classList.toggle("is-done", done[step] && step !== s.step);
                button.setAttribute("aria-current", step === s.step ? "step" : "false");
                const sub = button.querySelector(`[data-sub="${step}"]`);
                if (sub) sub.textContent = subs[step];
            });
            const setup = this.panel.querySelector("#sq_setup");
            if (setup) {
                const lic = s.status?.licence;
                const unlicensed = Boolean(lic && lic.known && !lic.licensed);
                const notReady = Boolean(s.status && !s.status.ready);
                const running = s.status?.setup?.state === "running";
                setup.hidden = !(unlicensed || notReady);
                const say = (id, text) => { const el = this.panel.querySelector(id); if (el) el.textContent = text; };
                if (unlicensed) {
                    say("#sq_setup_title", "Needs a SCIMAP Pro license");
                    say("#sq_setup_detail", "Segment & Quantify runs SCIMAP Pro, which has its own license.");
                    say("#sq_setup_open", "Add license");
                } else if (notReady) {
                    say("#sq_setup_title", running ? "Setting up segmentation" : "Set up segmentation");
                    say("#sq_setup_detail", running ? (s.status.setup.stages.find((x) => x.state === "running")?.label || "Working…")
                        : "PyTorch and SCIMAP Pro's segmentation, installed by Plexora.");
                    say("#sq_setup_open", running ? "Show" : "Set up");
                }
            }
            const noGpu = this.panel.querySelector("#sq_nogpu");
            if (noGpu) {
                const devices = s.status?.ready ? s.status.hello?.devices : null;
                let dismissed = this.noGpuDismissed;
                try { dismissed = dismissed || localStorage.getItem(NO_GPU_KEY) === "1"; } catch (_) { /* no storage */ }
                noGpu.hidden = dismissed || !devices || Boolean(devices.cuda || devices.mps);
            }
            this.panel.querySelectorAll("[data-step-move]").forEach((button) => {
                const next = steps[at + Number(button.dataset.stepMove)];
                button.disabled = !next;
            });
        }

        render() {
            this.renderPanel();
            if (!this.page) return;
            this.page.classList.toggle("is-folded", this.state.folded);
            const scroll = this.page.querySelector(".sq-page-body")?.scrollTop || 0;
            const content = this.train?.open ? this.train.page() : this.pages.render[this.state.step](this);
            this.page.replaceChildren(this.tab, content);
            const body = this.page.querySelector(".sq-page-body");
            if (body) body.scrollTop = scroll;
        }

        // -- previews ----------------------------------------------------------------------------

        viewRegion() {
            const bounds = this.ctx.layers?.viewport?.();
            if (!bounds) return null;
            let { minX, minY, maxX, maxY } = bounds;
            // The page covers the right of the image: preview what is visible.
            const canvas = document.getElementById("openseadragon_wrapper");
            const widthPx = canvas?.clientWidth || 0;
            const covered = this.page && !this.page.hidden && !this.state.folded
                ? canvas.getBoundingClientRect().right - this.page.getBoundingClientRect().left : 0;
            if (widthPx && covered > 0 && covered < widthPx) {
                maxX -= covered * ((maxX - minX) / widthPx);
            }
            return [minX, minY, maxX, maxY];
        }

        async previewView() {
            const region = this.viewRegion();
            if (!region) {
                this.state.previewError = "The image is not on screen yet.";
                this.render();
                return;
            }
            await this.previewRegion(region);
        }

        async previewRegion(region) {
            const s = this.state;
            const run = (this.previewRun = (this.previewRun || 0) + 1);
            s.previewing = true;
            s.previewCancelling = false;
            s.previewError = null;
            this.render();
            const settingsJson = this.previewKeySettings();
            try {
                const result = await this.api.preview({ ...this.settingsBody(), region });
                if (result.cancelled) return;
                const entry = { key: result.key, region: result.region, seconds: result.seconds, stats: result.stats,
                    pixelUnits: result.pixelUnits, settingsJson,
                    grown: this.values().target === "nuclei" && Number(s.cellExpansion) > 0 };
                s.previews = s.previews.filter((p) => p.key !== entry.key && !(sameRegion(p.region, entry.region)));
                s.previews.push(entry);
                if (s.previews.length > 8) s.previews = s.previews.slice(-8);
                s.focus = entry.key;
                this.save();
                this.loadImages();
                // Guided Tutorials (tutorials/segment.yaml) waits for a preview.
                window.dispatchEvent(new CustomEvent("plexora:segquant-previewed", { detail: { key: entry.key } }));
            } catch (error) {
                if (this.licenceRefused(error)) return;
                if (error.kind !== "Superseded" && error.kind !== "Cancelled") s.previewError = error.message;
            } finally {
                // A preview another one replaced leaves the spinner to the newer one.
                if (run === this.previewRun) {
                    s.previewing = false;
                    s.previewCancelling = false;
                    this.render();
                }
            }
        }

        /** Stop the preview being made: at the next tile, or within a few seconds. */
        async cancelPreview() {
            const s = this.state;
            if (!s.previewing || s.previewCancelling) return;
            s.previewCancelling = true;
            this.render();
            try { await this.api.cancelPreview(); } catch (_) { /* the preview ends by itself */ }
        }

        removePreview(key) {
            this.state.previews = this.state.previews.filter((p) => p.key !== key);
            this.images.delete(key);
            this.save();
            this.render();
            this.overlay?.invalidate?.();
        }

        clearPreviews() {
            this.state.previews = [];
            this.images.clear();
            this.save();
            this.render();
            this.overlay?.invalidate?.();
        }

        // -- Auto-optimise --------------------------------------------------------------------------
        //
        // On one preview's area: the scale check, then a seed sweep (the
        // server's /api/optimise). Every trial is kept as a preview on the
        // server, so Compare swaps pictures and Apply is a cache hit.

        optimiseTarget() {
            const s = this.state;
            return s.previews.find((p) => p.key === s.focus) || s.previews[s.previews.length - 1] || null;
        }

        async autoOptimise() {
            const s = this.state;
            const target = this.optimiseTarget();
            if (!target || s.optimise?.running) return;
            s.optimiseApplied = null;
            s.optimise = { running: true, done: 0, total: null, region: target.region };
            this.render();
            const poll = setInterval(async () => {
                try {
                    const p = await this.api.optimiseProgress();
                    if (s.optimise?.running) { Object.assign(s.optimise, { done: p.done || 0, total: p.total }); this.render(); }
                } catch (_) { /* the next tick tries again */ }
            }, POLL_MS);
            try {
                const result = await this.api.optimise({ ...this.settingsBody(), region: target.region });
                if (result.cancelled) {
                    s.optimise = null;
                } else {
                    s.optimise = { running: false, result, region: result.region,
                        pick: result.suggestion?.key || result.current?.key };
                    this.grid.open();
                }
            } catch (error) {
                if (this.licenceRefused(error)) { s.optimise = null; return; }
                s.optimise = { running: false, error: error.message };
            } finally {
                clearInterval(poll);
                this.render();
                this.overlay?.invalidate?.();
            }
        }

        async cancelOptimise() {
            if (!this.state.optimise?.running) return;
            this.state.optimise.cancelling = true;
            this.render();
            try { await this.api.optimiseCancel(); } catch (_) { /* the run ends by itself */ }
        }

        /** Every trial of the last Auto-optimize, the current settings first. */
        optimiseTrials() {
            const r = this.state.optimise?.result;
            if (!r) return [];
            return [r.current, ...(r.grid || []).flatMap((row) => row.trials)].filter(Boolean);
        }

        optimiseTrial(key) { return this.optimiseTrials().find((t) => t.key === key) || null; }

        /** The layers the Auto-optimize area's preview has, and those to draw. */
        optimiseLayers() {
            const o = this.state.optimise;
            const p = o && this.state.previews.find((q) => sameRegion(q.region, o.region));
            return p ? ["cells", "nuclei"].filter((t) => p.stats?.[t]) : [];
        }

        optimiseShow() {
            const o = this.state.optimise;
            const p = o && this.state.previews.find((q) => sameRegion(q.region, o.region));
            return p ? this.showFor(p) : this.state.show;
        }

        /** The window picked in the grid; the image shows it while the card is up. */
        pickOptimise(key) {
            if (!this.state.optimise?.result || !this.optimiseTrial(key)) return;
            this.state.optimise.pick = key;
            this.render();
            this.grid.draw();
            this.overlay?.invalidate?.();
        }

        openOptimiseGrid() { this.grid.open(); }

        dismissOptimise() {
            this.state.optimise = null;
            this.render();
            this.overlay?.invalidate?.();
        }

        /** Write the suggestion into the Model step's settings, then show its
         *  preview (already on the server, so nothing is segmented again). */
        async applyOptimise() {
            const o = this.state.optimise;
            const pick = this.optimiseTrial(o?.pick);
            if (!pick || pick.key === o.result.current?.key) { this.dismissOptimise(); return; }
            const s = this.state;
            const cur = o.result.current || {};
            const um = (v) => `${Number(v).toPrecision(3)} µm/px`;
            const changes = [];
            if (pick.seed !== cur.seed) changes.push(`Seed threshold ${cur.seed.toFixed(2)} → ${pick.seed.toFixed(2)}`);
            if ((pick.modelPixelSize || null) !== (cur.modelPixelSize || null)) {
                changes.push(pick.modelPixelSize ? `Model scale ${um(pick.modelPixelSize)}` : "Back to the file's scale");
            }
            const before = { params: { ...s.params }, modelPixelSize: s.modelPixelSize };
            const params = { ...s.params };
            if (pick.seed === o.result.defaultSeed) delete params.seedThreshold;
            else params.seedThreshold = pick.seed;
            s.params = params;
            s.modelPixelSize = pick.modelPixelSize || null;
            s.optimise = null;
            this.save();
            await this.previewRegion(o.region);
            // Said on the page until the settings change again: what was
            // applied, the counts it gives, and Undo.
            s.optimiseApplied = { changes, before, region: o.region, settingsJson: this.previewKeySettings(),
                nuclei: [cur.objects, pick.objects] };
            this.flash(s.focus);
        }

        /** Put back the settings from before Apply (their preview is cached). */
        async undoOptimise() {
            const a = this.state.optimiseApplied;
            if (!a) return;
            this.state.params = { ...a.before.params };
            this.state.modelPixelSize = a.before.modelPixelSize || null;
            this.state.optimiseApplied = null;
            this.save();
            await this.previewRegion(a.region);
            this.flash(this.state.focus);
        }

        /** Highlight one preview for a moment, after its settings changed. */
        flash(key) {
            this.state.freshKey = key;
            this.render();
            clearTimeout(this.flashTimer);
            this.flashTimer = setTimeout(() => { this.state.freshKey = null; this.render(); }, 2400);
        }

        resetModelScale() { this.set({ modelPixelSize: null }); }

        loadImage(key, show) {
            if (this.images.has(key)) return;
            const img = new Image();
            img.onload = () => this.overlay?.invalidate?.();
            img.onerror = () => { this.images.delete(key); };
            img.src = this.api.previewUrl(key, show);
            this.images.set(key, img);
        }

        focusPreview(p) {
            this.state.focus = p.key;
            const viewer = this.ctx.viewer?.viewer || this.ctx.viewer;
            const item = viewer?.world?.getItemAt?.(0);
            const scale = 2 ** (this.ctx.config?.extraZoomLevels || 0);
            if (item && window.OpenSeadragon) {
                const [x0, y0, x1, y1] = p.region;
                const rect = item.imageToViewportRectangle(x0 * scale, y0 * scale, (x1 - x0) * scale, (y1 - y0) * scale);
                viewer.viewport.fitBounds(rect);
            }
            this.render();
            this.overlay?.invalidate?.();
        }

        /** What to draw for one preview: the layers chosen under Show that
         *  this preview has; all it has when it has none of them. */
        showFor(p) {
            const have = ["cells", "nuclei"].filter((t) => p.stats?.[t]);
            const want = String(this.state.show || "").split(",").filter((t) => have.includes(t));
            return (want.length ? want : have).join(",") || this.state.show;
        }

        loadImages() {
            for (const p of this.state.previews) {
                if (this.images.has(p.key)) continue;
                const img = new Image();
                img.onload = () => this.overlay?.invalidate?.();
                img.onerror = () => { this.images.delete(p.key); };
                img.src = this.api.previewUrl(p.key, this.showFor(p));
                this.images.set(p.key, img);
            }
        }

        drawOverlay(opts) {
            const g = opts.context;
            // While Fine-tune is open its boxes are what is drawn (segquantTrain.js).
            if (!g || this.train?.open) return;
            // Review shows the run's own cells (and its corrections); a preview patch
            // drawn over them reads as part of the result. Measure has no previews.
            if (this.state.step === "review" || this.state.step === "measure") return;
            const current = this.previewKeySettings();
            const px = opts.px || 1;
            // While an Auto-optimise result is up, its area shows the trial
            // chosen under Compare in place of the preview's own picture.
            const o = this.state.optimise?.result ? this.state.optimise : null;
            const compareKey = o ? o.pick : null;
            for (const p of this.state.previews) {
                const [x0, y0, x1, y1] = p.region;
                const swap = Boolean(compareKey) && sameRegion(p.region, o.region);
                if (swap) this.loadImage(compareKey, this.showFor(p));
                const img = this.images.get(swap ? compareKey : p.key);
                if (img?.complete && img.naturalWidth > 1) {
                    g.save();
                    g.imageSmoothingEnabled = false;
                    g.globalAlpha = swap || p.settingsJson === current ? 1 : 0.45;
                    g.drawImage(img, x0, y0, x1 - x0, y1 - y0);
                    g.restore();
                }
                g.save();
                g.lineWidth = 1.6 * px;
                g.strokeStyle = p.key === this.state.focus ? "rgba(56,189,248,0.95)" : "rgba(255,255,255,0.7)";
                if (p.settingsJson !== current) g.setLineDash([6 * px, 5 * px]);
                g.strokeRect(x0, y0, x1 - x0, y1 - y0);
                g.restore();
            }
        }

        // -- run ------------------------------------------------------------------------------------

        async startRun() {
            const s = this.state;
            s.starting = true;
            s.used = null;
            s.useError = null;
            this.render();
            const percentiles = s.measure.percentiles;
            const statistics = ["mean", "sum"].concat(percentiles ? ["median"] : []);
            try {
                const answer = await this.api.run({
                    ...this.settingsBody(),
                    folder: s.folder || null,
                    ifExists: s.ifExists,
                    scope: s.scope,
                    name: s.scope === "dataset" ? null : s.fileName || null,
                    measure: {
                        features: ["morphology", ...s.measure.features.filter((f) => f !== "compartments" || this.hasNuclei())],
                        statistics,
                        percentiles: percentiles ? [95] : null,
                    },
                });
                if (answer.runs) {
                    s.batch = answer;
                    s.job = this.ownRun(answer);
                    this.pollBatch();
                } else {
                    s.batch = null;
                    s.job = answer;
                }
                this.save();
                this.poll();
            } catch (error) {
                if (this.licenceRefused(error)) return;
                s.job = { state: "failed", error: error.message };
            } finally {
                s.starting = false;
                this.render();
            }
        }

        // -- Measure a mask ---------------------------------------------------------------------

        /** A mask file, from Plexora's own file explorer, starting beside the image. */
        async chooseMask(kind) {
            const picker = window.PlexoraPathPicker || window.PlexoraFileExplorer;
            if (!picker || typeof picker.pick !== "function") return;
            const s = this.state;
            const current = kind === "cells" ? s.maskPath : s.nucleiPath;
            const image = s.project?.image || "";
            const chosen = await picker.pick({
                title: kind === "cells" ? "Choose the cell mask" : "Choose the nuclei mask",
                description: "A label image the size of this image: each cell's pixels hold its id, 0 is background.",
                select: "one", windowId: "segquant-mask",
                start: current ? current.replace(/[\\/][^\\/]*$/, "") : image.replace(/[\\/][^\\/]*$/, ""),
                accept: { files: [".tif", ".tiff"], datasets: ["zarr"] },
                primary: "Use this mask",
            });
            const path = chosen ? (typeof chosen === "string" ? chosen : chosen.path || chosen[0]) : null;
            const chosenPath = path ? (typeof path === "string" ? path : path.path) : null;
            if (chosenPath) this.setMask(kind, chosenPath);
            return chosenPath;
        }

        /** "Quantify from a mask" (a project without one): choose it, then the Measure page. */
        async measureFromFile() {
            if (await this.chooseMask("cells")) this.go("measure");
        }

        setMask(kind, path) {
            const s = this.state;
            if (kind === "cells") { s.maskPath = path || ""; s.maskProblem = null; } else { s.nucleiPath = path || ""; s.nucleiProblem = null; }
            s.measureError = null;
            this.save();
            this.render();
            if (path) this.checkMask(kind);
        }

        /** Whether the server can measure it as this image's mask: said at once, not at Measure. */
        async checkMask(kind) {
            const s = this.state;
            const path = kind === "cells" ? s.maskPath : s.nucleiPath;
            if (!path) return;
            s.checkingMask = true;
            this.render();
            let problem = null;
            try {
                problem = (await this.api.maskCheck(path))?.problem || null;
            } catch (error) {
                problem = error.message;
            }
            // Only the answer for the path still chosen.
            if ((kind === "cells" ? s.maskPath : s.nucleiPath) === path) {
                if (kind === "cells") s.maskProblem = problem; else s.nucleiProblem = problem;
            }
            s.checkingMask = false;
            this.render();
        }

        async startMeasure() {
            const s = this.state;
            s.starting = true;
            s.used = null;
            s.useError = null;
            s.measureError = null;
            this.render();
            const percentiles = s.measure.percentiles;
            const whole = s.scope === "dataset" && Boolean(s.project?.dataset);
            try {
                const answer = await this.api.measure({
                    scope: whole ? "dataset" : "image",
                    cells: whole ? null : s.maskPath,
                    nuclei: whole ? null : s.nucleiPath || null,
                    folder: s.folder || null,
                    ifExists: s.ifExists,
                    name: whole ? null : s.fileName || null,
                    measure: {
                        features: ["morphology", ...s.measure.features.filter((f) => f !== "compartments" || s.nucleiPath)],
                        statistics: ["mean", "sum"].concat(percentiles ? ["median"] : []),
                        percentiles: percentiles ? [95] : null,
                    },
                });
                if (answer.runs) {
                    s.batch = answer;
                    s.job = this.ownRun(answer);
                    this.pollBatch();
                } else {
                    s.batch = null;
                    s.job = answer;
                }
                this.save();
                this.poll();
            } catch (error) {
                if (this.licenceRefused(error)) return;
                s.measureError = error.message;
            } finally {
                s.starting = false;
                this.render();
            }
        }

        hasNuclei() {
            const t = this.state.target;
            return t === "nuclei" || t === "both" || (t === "auto" && (this.model()?.targets || []).includes("nuclei"));
        }

        /** This image's run inside a dataset run. */
        ownRun(batch) {
            return (batch?.runs || []).find((r) => r.project === this.ctx.datasource) || null;
        }

        pollBatch() {
            clearTimeout(this.batchTimer);
            const batch = this.state.batch;
            if (!batch?.id || batch.finished) return;
            this.batchTimer = setTimeout(async () => {
                try {
                    const next = await this.api.batch(batch.id);
                    this.state.batch = next;
                    const own = this.ownRun(next);
                    if (own && this.state.job?.id !== own.id) { this.state.job = own; this.poll(); }
                    this.renderPanel();
                    // Every page shows a dataset run that is still going (batchStrip).
                    this.render();
                } catch (_) { /* try again */ }
                this.pollBatch();
            }, document.hidden ? POLL_MS * 3 : POLL_MS * 2);
        }

        async cancelBatch() {
            const id = this.state.batch?.id;
            if (!id) return;
            try {
                this.state.batch = await this.api.cancelBatch(id);
            } catch (error) {
                this.state.previewError = error.message;
            }
            this.render();
        }

        /** The dataset run this page started, else one still going that holds this image. */
        async resumeBatch() {
            const id = this.state.restoredBatchId;
            try {
                let batch = id ? await this.api.batch(id).catch(() => null) : null;
                if (!batch || batch.finished) {
                    const active = (await this.api.activeBatch())?.batch;
                    if (active) batch = active;
                }
                if (!batch) return;
                this.state.batch = batch;
                this.render();
                this.pollBatch();
            } catch (_) { /* gone */ }
        }

        async resumeJob() {
            let id = this.state.restoredJobId;
            try {
                // Nothing remembered in this browser (another browser, cleared
                // storage, an image a dataset run did without it being open):
                // the image's newest run, as the server keeps them.
                if (!id) id = (await this.api.jobs())?.jobs?.[0]?.id;
                if (!id) return;
                this.state.job = await this.api.job(id);
                this.render();
                this.poll();
            } catch (_) { /* gone */ }
        }

        poll() {
            clearTimeout(this.timer);
            const job = this.state.job;
            if (!job?.id) return;
            // A finished run is attached by the server a moment later: keep
            // asking until that is recorded too.
            if (["failed", "cancelled", "interrupted"].includes(job.state)) return;
            if (job.state === "done" && job.attached) {
                if (job.attached.state === "attached" && this.state.used !== job.id) {
                    this.state.used = job.id;
                    this.save();
                    // Corrections were asked about when the run finished, before
                    // it was added: ask again, or the page says "not in the
                    // project" under "Added to this project" until a reload.
                    this.edit?.load?.(true);
                    this.render();
                }
                return;
            }
            this.timer = setTimeout(async () => {
                try {
                    const next = await this.api.job(job.id);
                    const finished = next.state === "done" && this.state.job?.state !== "done";
                    this.state.job = next;
                    if (finished) {
                        this.state.step = "review";
                        this.save();
                        this.overlay?.invalidate?.();
                    }
                    this.render();
                    if (finished) {
                        window.dispatchEvent(new CustomEvent("plexora:segquant-run-finished", { detail: { job: next.id, kind: next.kind || "segment" } }));
                    }
                } catch (_) { /* try again */ }
                this.poll();
            }, document.hidden ? POLL_MS * 3 : POLL_MS);
        }

        async cancelRun() {
            if (!this.state.job?.id) return;
            try {
                this.state.job = await this.api.cancel(this.state.job.id);
            } catch (error) {
                this.state.previewError = error.message;
            }
            this.render();
            this.poll();
        }

        async useRun() {
            const s = this.state;
            if (!s.job?.id) return;
            s.using = true;
            s.useError = null;
            this.render();
            try {
                await this.api.use(s.job.id);
                s.used = s.job.id;
                this.save();
                // Core's reload event reloads this tab; this is for a tab that missed it.
                setTimeout(() => window.location.reload(), 3000);
            } catch (error) {
                s.useError = error.message;
            } finally {
                s.using = false;
                this.render();
            }
        }
    }

    function sameRegion(a, b) {
        return a && b && a.length === 4 && a.every((v, i) => Math.abs(v - b[i]) < 2);
    }

    window.SegquantSidebarController = SegquantSidebarController;

    if (window.Plexora) {
        window.Plexora.registerPlugin({
            name: "segquant",
            help: {
                summary: "Find cells in the image with SCIMAP Pro and measure them. "
                    + "Choose a model, preview it on the part you are looking at, run it on the "
                    + "whole image, then use the cells in this project.",
                shortcuts: [{ keys: "[", label: "Previous step" }, { keys: "]", label: "Next step" }],
            },
            // The Review step draws the run's cells through its own colour table
            // (segquantEdit.js): a deleted cell vanishes, a picked one lights up,
            // at once, before anything is saved. Drawn only when Review asks.
            ownsCellLayer: true,
            preferredCellMode: "outlines",
            cellLayerOnDemand: true,
            supportedCellModes: ["none", "centroids", "outlines", "filled"],
            // The selection-provider shape core expects from a layer's owner,
            // answering "nothing" as QC's does: colour goes through the table.
            createInstance() {
                return {
                    getSelectedIds: async () => new Set(),
                    supportsColorCoding: () => false,
                    getColorCodedRanges: () => ({}),
                };
            },
            createSidebarController(ctx) {
                return new SegquantSidebarController(ctx);
            },
        });
    }

    // Guided Tutorials (../tutorials/segment.yaml): a step page opened on the way in, setup done as a
    // fact, and the controls the pages build in script, by name. Guarded: core's tutorials.js and
    // guide.js may not be on the page.
    const live = () => window.__plexora?.plugins?.get?.("segquant")?.sidebarController || null;
    const shown = (node) => Boolean(node && !node.hidden && node.getClientRects().length);
    const onPage = (selector) => () => Array.from(document.querySelectorAll(`.sq-page ${selector}`)).find(shown) || null;
    const tutorials = window.PlexoraTutorials;
    if (tutorials && typeof tutorials.reveal === "function") {
        const page = (step) => () => { const c = live(); if (c && c.state.step !== step) c.go(step); };
        tutorials.reveal("segquant.model", page("model"));
        tutorials.reveal("segquant.preview", page("preview"));
        tutorials.reveal("segquant.run", page("run"));
        tutorials.reveal("segquant.review", page("review"));
    }
    if (tutorials && typeof tutorials.fact === "function") {
        tutorials.fact("segquant.ready", () => {
            const status = live()?.state?.status;
            if (status) return Boolean(status.ready);
            try { return localStorage.getItem(READY_KEY) === "1"; } catch (_) { return false; }
        });
    }
    (window.PlexoraGuideReady = window.PlexoraGuideReady || []).push((guide) => {
        guide.anchors("*", {
            // Set up, only while setup is needed (the footer's primary button is Preview after).
            "segquant.setup": () => (live()?.state?.status && !live().state.status.ready
                ? onPage(".sq-page-foot .sq-button.is-primary")() : null),
            "segquant.model": onPage(".sq-model-row"),
            "segquant.inputs": onPage(".sq-inputs"),
            "segquant.find": onPage(".sq-find"),
            "segquant.pixel": onPage(".sq-page-foot .sq-foot-meta"),
            "segquant.preview-go": onPage(".sq-hero-button"),
            "segquant.optimise": onPage(".sq-opt-go"),
            // Run's Measure card: the one that holds "Intensity, position, size".
            "segquant.measure": () => Array.from(document.querySelectorAll(".sq-page .sq-list"))
                .find((list) => shown(list) && list.querySelector(".sq-switch-track")) || null,
            "segquant.save": onPage(".sq-save"),
            "segquant.run-go": onPage(".sq-page-foot .sq-button.is-primary"),
            "segquant.result": onPage(".sq-hero"),
            "segquant.editbar": "#sq_edit_bar",
            "segquant.next": onPage(".sq-next"),
        });
    });
})();
