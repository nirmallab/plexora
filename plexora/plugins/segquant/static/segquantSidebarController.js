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

    const POLL_MS = 1000;

    class SegquantSidebarController {
        constructor(ctx) {
            this.ctx = ctx;
            this.api = window.SegquantApi(ctx);
            this.pages = window.SegquantPages;
            this.modelsWindow = new window.SegquantModels(this);
            this.state = {
                step: "model", folded: false,
                status: null, project: null, models: [],
                modelId: null, channels: [], groupsEdit: null, roles: {}, rows: [], channelsEdited: false,
                target: null, cellExpansion: null, params: {}, settingsOpen: false,
                previews: [], show: "cells,nuclei", previewing: false, previewError: null, focus: null,
                measure: { features: [], percentiles: false },
                folder: "", outputs: null, ifExists: "keep",
                job: null, starting: false, used: null, using: false, useError: null,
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
            await this.checkSetup();
            await this.resumeJob();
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
            clearTimeout(this.timer);
            this.modelsWindow.close();
            this.undock?.();
            this.overlay?.remove?.();
            this.undock = null;
        }

        onShow() {
            this.shown = true;
            if (this.page) this.page.hidden = false;
            this.overlay?.setVisible?.(true);
        }

        onHide() {
            this.shown = false;
            if (this.page) this.page.hidden = true;
            this.overlay?.setVisible?.(false);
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
                folder: s.folder, ifExists: s.ifExists, jobId: s.job?.id || null, used: s.used,
            };
            try { localStorage.setItem(this.storageKey, JSON.stringify(draft)); } catch (_) { /* full or off */ }
        }

        restore() {
            let draft = null;
            try { draft = JSON.parse(localStorage.getItem(this.storageKey) || "null"); } catch (_) { draft = null; }
            if (!draft) return;
            const s = this.state;
            for (const key of ["step", "modelId", "channels", "groupsEdit", "channelsEdited", "target",
                "cellExpansion", "params", "paramsByModel", "previews", "show", "measure", "folder", "ifExists", "used"]) {
                if (draft[key] !== undefined && draft[key] !== null) s[key] = draft[key];
            }
            s.restoredJobId = draft.jobId || null;
            if (!this.pages.STEPS.includes(s.step)) s.step = "model";
        }

        // -- loading -----------------------------------------------------------------

        async checkSetup() {
            try {
                this.state.status = await this.api.status();
            } catch (error) {
                this.state.status = { ready: false, error: error.message };
            }
            try {
                this.state.project = await this.api.project();
            } catch (error) {
                this.state.project = { problems: [{ kind: "no-image", text: error.message }], channels: [] };
            }
            this.state.outputs = this.state.project?.outputs || null;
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
            this.api.outputs(this.state.folder).then((out) => { this.state.outputs = out; this.render(); })
                .catch((error) => { this.state.outputs = null; this.state.previewError = error.message; this.render(); });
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

        openModels(id = null) { this.modelsWindow.open(id); }

        // -- SCIMAP Pro's license and Set up segmentation ----------------------------

        licenceDialog() {
            window.SegquantLicence.open(this, { onDone: () => this.checkSetup() });
        }

        startTrial() {
            const url = this.state.status?.licence?.trial_url;
            if (url) window.open(url, "_blank", "noopener");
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

        setShow(show) {
            this.state.show = show;
            this.images.clear();
            this.save();
            this.render();
            this.loadImages();
        }

        // -- steps and the page ----------------------------------------------------------------

        go(step) {
            if (!this.pages.STEPS.includes(step)) return;
            this.state.step = step;
            this.state.folded = false;
            if (step === "run") this.refreshOutputs();
            this.save();
            this.render();
        }

        move(delta) {
            const steps = this.pages.STEPS;
            const next = steps[steps.indexOf(this.state.step) + delta];
            if (next) this.go(next);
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
                run: s.job && !["done", "failed", "cancelled", "interrupted"].includes(s.job.state)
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
            const content = this.pages.render[this.state.step](this);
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
            s.previewing = true;
            s.previewError = null;
            this.render();
            const settingsJson = this.previewKeySettings();
            try {
                const result = await this.api.preview({ ...this.settingsBody(), region });
                const entry = { key: result.key, region: result.region, seconds: result.seconds, stats: result.stats,
                    pixelUnits: result.pixelUnits, settingsJson };
                s.previews = s.previews.filter((p) => p.key !== entry.key && !(sameRegion(p.region, entry.region)));
                s.previews.push(entry);
                if (s.previews.length > 8) s.previews = s.previews.slice(-8);
                s.focus = entry.key;
                this.save();
                this.loadImages();
            } catch (error) {
                if (this.licenceRefused(error)) return;
                if (error.kind !== "Superseded") s.previewError = error.message;
            } finally {
                s.previewing = false;
                this.render();
            }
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

        loadImages() {
            for (const p of this.state.previews) {
                if (this.images.has(p.key)) continue;
                const img = new Image();
                img.onload = () => this.overlay?.invalidate?.();
                img.onerror = () => { this.images.delete(p.key); };
                img.src = this.api.previewUrl(p.key, this.state.show);
                this.images.set(p.key, img);
            }
        }

        drawOverlay(opts) {
            const g = opts.context;
            if (!g) return;
            const current = this.previewKeySettings();
            const px = opts.px || 1;
            for (const p of this.state.previews) {
                const [x0, y0, x1, y1] = p.region;
                const img = this.images.get(p.key);
                if (img?.complete && img.naturalWidth > 1) {
                    g.save();
                    g.imageSmoothingEnabled = false;
                    g.globalAlpha = p.settingsJson === current ? 1 : 0.45;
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
                s.job = await this.api.run({
                    ...this.settingsBody(),
                    folder: s.folder || null,
                    ifExists: s.ifExists,
                    measure: {
                        features: ["morphology", ...s.measure.features.filter((f) => f !== "compartments" || this.hasNuclei())],
                        statistics,
                        percentiles: percentiles ? [95] : null,
                    },
                });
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

        hasNuclei() {
            const t = this.state.target;
            return t === "nuclei" || t === "both" || (t === "auto" && (this.model()?.targets || []).includes("nuclei"));
        }

        async resumeJob() {
            const id = this.state.restoredJobId;
            if (!id) return;
            try {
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
                    }
                    this.render();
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
            ownsCellLayer: false,
            createSidebarController(ctx) {
                return new SegquantSidebarController(ctx);
            },
        });
    }
})();
