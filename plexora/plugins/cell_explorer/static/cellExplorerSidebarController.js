/**
 * cellExplorerSidebarController.js - the panel, and the plugin's registration.
 *
 * Orchestration only. What a colour is lives in cellExplorerColors.js, what is
 * on the wire in cellExplorerApi.js, what the user chose in
 * cellExplorerState.js, and the two mode-specific panels in their own files.
 *
 * The costs of the three kinds of change are kept apart on purpose, because
 * keeping them apart is what makes the tool usable on a real slide:
 *
 *   palette / colour / visibility / range / opacity
 *       -> rebuild the lookup table, redraw. No request. No geometry.
 *   a different column
 *       -> one request, cached afterwards. Geometry untouched.
 *   a different project
 *       -> a page load, which is the only time any of this is rebuilt.
 *
 * Registration is at the bottom because this file is loaded last (see
 * PLUGIN.scripts): by then every class it names exists.
 */
class CellExplorerSidebarController {

    /** Long enough that a run of clicks is one save, short enough that closing
     *  the tab straight after a change does not lose it. */
    static AUTOSAVE_MS = 800;

    /** Z / X: the previous / next overlay column. The same two keys
     *  Thresholding steps its markers with, and QC its comparison channel --
     *  each only while its own card is the selected one (acceptsKeys). */
    static COLUMN_KEYS = { z: -1, x: 1 };

    /** A window event a Guided Tutorial step can wait for. */
    static announce(name, detail) {
        if (typeof window === "undefined" || typeof window.dispatchEvent !== "function"
                || typeof CustomEvent !== "function") return;
        window.dispatchEvent(new CustomEvent(name, { detail }));
    }

    //: Every block of the panel below the two empty states, in document order.
    //: Listed because the mask wait replaces all of them at once; render() puts
    //: each one back according to what the current column is. A block added to
    //: panel.html and forgotten here stays visible behind the wait.
    static PANEL_BLOCKS = [
        "cell_explorer_toolbar",
        "cell_explorer_override",
        "cell_explorer_status",
        "cell_explorer_legend_section",
        "cell_explorer_continuous",
        "cell_explorer_roi_launch",
        "cell_explorer_footer",
    ];

    constructor(ctx) {
        this.ctx = ctx;
        this.api = new CellExplorerApi(ctx);
        this.state = new CellExplorerState();
        this.legend = null;
        //: Listens for ROI hovers and answers them with a composition summary.
        //: Null until setup(), like every other module here.
        this.roiBridge = null;
        this.continuous = null;
        this.variableSelect = null;
        this.controller = null;
        this._saveTimer = null;
        this._saving = null;
        //: A pending lookup-table rebuild, so a run of changes inside one frame
        //: costs one. See recolor().
        this._recolorFrame = null;
        //: The last reading from core's mask-conversion poll, and whether the
        //: user has chosen not to wait for it. See renderMaskWait().
        this._maskProgress = { progress: null, message: "" };
        this._maskSkipped = false;
        //: Whether the category filter is unfolded. See paintSearch().
        this._searchOpen = false;
        //: Whether Z / X are listening: while the panel is on screen (onShow
        //: to onHide), never behind another tool or a routed page.
        this._keysArmed = false;
        this._onKeyDown = (event) => this.onColumnKey(event);
    }

    // -- lifecycle ----------------------------------------------------------

    setup() {
        this.legend = new CellExplorerLegend(this.el("cell_explorer_legend"), {
            onColor: (label, hex) => {
                this.state.setColor(this.state.column, label, hex);
                this.recolor();
                this.scheduleSave();
            },
            onVisibility: (label, hidden) => {
                this.state.setHidden(this.state.column, label, hidden);
                this.recolor();
                this.render();
                this.scheduleSave();
                CellExplorerSidebarController.announce("plexora:cell-explorer-visibility", { hidden });
            },
        });

        this.continuous = new CellExplorerContinuous(
            this.el("cell_explorer_continuous"), {
                onRange: (low, high) => {
                    this.state.setRange(this.state.column, low, high);
                    this.recolor();
                    this.render();
                    this.scheduleSave();
                },
                onPalette: (palette) => {
                    this.state.setPalette(this.state.column, palette);
                    this.recolor();
                    this.render();
                    this.scheduleSave();
                },
                onCustomColor: (end, hex) => {
                    this.state.setCustomColor(this.state.column, end, hex);
                    this.recolor();
                    this.render();
                    this.scheduleSave();
                },
                onHidden: (hidden) => {
                    this.state.setContinuousHidden(this.state.column, hidden);
                    this.recolor();
                    this.render();
                    this.scheduleSave();
                    CellExplorerSidebarController.announce("plexora:cell-explorer-visibility", { hidden });
                },
            });

        // The bridge from this plugin's variable to the ROI plugin's geometry.
        // Built unconditionally: with no ROI plugin loaded it simply never
        // hears an event, which is cheaper than asking whether one is there.
        this.roiBridge = new CellExplorerRoiBridge(this.ctx, this.state);
        // Colour-by asked from outside the panel, and the table changing
        // underneath it. Guarded like a plugin global elsewhere would be, so a
        // descriptor that forgot the file degrades to "nobody answers" rather
        // than a panel that throws on open.
        this.analysisBridge = typeof CellExplorerAnalysisBridge === "function"
            ? new CellExplorerAnalysisBridge(this).attach() : null;
        // The cells picked anywhere in the app (a lasso on an embedding, a
        // region), drawn through this panel's colour table.
        this.selectionLayer = typeof CellExplorerSelection === "function"
            ? new CellExplorerSelection(this).attach() : null;
        // What a plugin's annotation draws besides its colours (a pair's links and density), with a switch each.
        this.annotationLayers = typeof CellExplorerAnnotationLayers === "function"
            ? new CellExplorerAnnotationLayers(this) : null;
        this.bindEmbeddingButton();

        this.bindVariablePicker();
        this.bindLegendControls();
        this.bindOverride();

        // Alongside, not instead of. An ROI summarised against an overlay that
        // has just been folded away answers a question about a picture the user
        // can no longer see -- so this is the one place in the app that asks for
        // two tools at once. See toolLoader's coexisting pair.
        this.el("cell_explorer_open_roi")?.addEventListener("click", async () => {
            // Asking for the ROI tool is the first honest sign that regions are
            // about to be hovered, and the positions behind a summary are a
            // whole-slide fetch. Started here, it is usually finished before the
            // first region even exists.
            this.roiBridge?.warm();
            await window.PlexoraToolLoader?.openToolAlongside("roi", "cell_explorer");
            // Opened to look at regions, not to draw them. ROI keeps whatever
            // tool was last in its hand across being switched away and back, and
            // a pen still held from earlier would turn the next drag on the image
            // into a shape instead of a pan. ROI puts it down on hearing this --
            // an event rather than a call, the same way the hover summaries
            // travel, so neither plugin names the other's classes.
            window.dispatchEvent(new CustomEvent("plexora:roi-overlay",
                { detail: { from: "cell_explorer" } }));
        });

        // The footer's Z and X are buttons too: a click steps as the key does,
        // and a step off either end of the list is greyed out
        // (paintColumnSteps).
        this.el("cell_explorer_footer")?.addEventListener("click", (event) => {
            const button = event.target.closest?.("[data-column-step]");
            if (button && !button.disabled) this.stepColumn(Number(button.dataset.columnStep));
        });

        this.el("cell_explorer_requirements")?.addEventListener("click", async () => {
            // Core asks for what this plugin declared, centrally, so another
            // plugin needing the same thing finds it already answered. A plugin
            // must never grow its own "type a column name" box.
            const satisfied = await this.ctx.requirements?.require(
                ["segmentation", "role:x", "role:y"]);
            if (satisfied) window.location.reload();
        });

        // The mask this panel is waiting for. Core owns the poll -- one loop
        // asking the server, whatever number of plugins care about the answer --
        // so all three of these are readings, not requests.
        const onMaskProgress = (event) => {
            this._maskProgress = {
                progress: event.detail?.progress ?? null,
                message: event.detail?.message || "",
            };
            this.renderMaskWait();
        };
        const onMaskReady = () => {
            this._maskProgress = { progress: 100, message: "" };
            // Core has already turned the layer on by now (adoptSegmentation),
            // so the colours have somewhere to land -- but the table was built
            // while nothing was drawing, and applyLUT is owner-gated.
            this.recolor();
            this.render();
        };
        const onMaskFailed = (event) => {
            // Nothing is coming, so waiting is no longer honest. The panel falls
            // back to what it can draw and says what happened, in the same place
            // it would have said the mask was on its way.
            this._maskSkipped = true;
            this._maskProgress = {
                progress: null,
                message: event.detail?.error || "",
            };
            this.state.error = "The segmentation mask could not be prepared.";
            window.__plexora?.viewerControls?.fallBackToCentroids?.();
            this.render();
        };
        window.addEventListener("plexora:segmentation-progress", onMaskProgress);
        window.addEventListener("plexora:segmentation-ready", onMaskReady);
        window.addEventListener("plexora:segmentation-failed", onMaskFailed);
        this.ctx.onCleanup?.(() => {
            window.removeEventListener("plexora:segmentation-progress", onMaskProgress);
            window.removeEventListener("plexora:segmentation-ready", onMaskReady);
            window.removeEventListener("plexora:segmentation-failed", onMaskFailed);
        });

        // A time series' table: another frame is other rows, so the colours
        // are read again for it (the values are cached per frame). A recolor
        // alone would rebuild the table from the previous frame's ids and
        // codes, so every id on this frame would wear another cell's colour.
        let shownFrame = this.ctx.view?.tableFrame?.() ?? null;
        this.ctx.view?.onChange?.(() => {
            const frame = this.ctx.view?.tableFrame?.() ?? null;
            if (frame === shownFrame) return;
            shownFrame = frame;
            if (this.state.column) this.select(this.state.column, { persist: false });
        });

        this.el("cell_explorer_mask_wait_skip")?.addEventListener("click", async () => {
            // An explicit "I would rather see something", which is a different
            // thing from the silent substitution this wait replaced. The mask
            // still takes over when it lands -- fallBackToCentroids marks these
            // centroids as standing in for it.
            await window.__plexora?.viewerControls?.fallBackToCentroids?.();
            this._maskSkipped = true;
            this.recolor();
            this.render();
        });

        // The Cells control is core's, and the panel follows it rather than
        // duplicating it: which representation is showing is worth remembering
        // per project, and it is the user's choice wherever they made it.
        //
        // Filtered on the layer the event names. With several tools loaded, that
        // control edits ONE of them, and a mode change belonging to another
        // plugin used to be written straight into this project's saved
        // preference -- so opening a second tool and clicking Outlines quietly
        // replaced Cell Explorer's Filled for every future session.
        const onMode = (event) => {
            if (event.detail?.layer !== "cell_explorer") return;
            const mode = event.detail?.mode;
            if (!mode || mode === this.state.settings.display.mode) return;
            this.state.setMode(mode);
            this.scheduleSave();
        };
        window.addEventListener("plexora:cell-mode-changed", onMode);

        // Same arrangement for opacity, which used to be a slider in this panel.
        // Core owns the control; this plugin owns remembering where the user put
        // it for THIS project.
        const onOpacity = (event) => {
            if (event.detail?.layer !== "cell_explorer") return;
            const value = Number(event.detail?.value);
            if (!Number.isFinite(value)) return;
            this.state.setOpacity(value);
            this.scheduleSave();
        };
        window.addEventListener("plexora:cell-layer-opacity-changed", onOpacity);
        const onQc = (event) => this.onQcChanged(event);
        window.addEventListener("plexora:qc-changed", onQc);

        this.ctx.onCleanup?.(() => {
            window.removeEventListener("plexora:cell-mode-changed", onMode);
            window.removeEventListener("plexora:cell-layer-opacity-changed", onOpacity);
            window.removeEventListener("plexora:qc-changed", onQc);
        });
        this.ctx.onCleanup?.(() => this.destroy());
    }

    /** ViewerSidebar's restore hook, awaited alongside every other module's. */
    async fetchSaved() {
        try {
            const [stored, catalogue] = await Promise.all([
                this.api.state(), this.api.variables(),
            ]);
            this.state.adopt(stored);
            this.state.descriptors = catalogue.variables || [];
            this.state.canDraw = catalogue.can_draw || this.state.canDraw;
        } catch (error) {
            window.PlexoraErrors?.report(error, { component: "cell_explorer", action: "fetch" });
            this.state.error = "Could not load this project's metadata.";
        }
        return null;
    }

    /**
     * The variable list alone, read again: the table gained a column, or an
     * agent asks for one. Not fetchSaved -- adopting the stored settings
     * there would throw away a change the save debounce has not written yet
     * (and clear `dirty`, so it never would be).
     */
    async fetchCatalogue() {
        const catalogue = await this.api.variables();
        this.state.descriptors = catalogue.variables || [];
        this.state.canDraw = catalogue.can_draw || this.state.canDraw;
    }

    async applyOrDefault() {
        this.restoreOpacity();
        this.restoreMode();
        // What this page view was opened asking to show, from
        // `plexora.view(overlay=...)`. Absent on every ordinary load, where
        // chooseColumn decides exactly as it always has. Already applied with
        // `persist: false` below, so honouring it does not overwrite the
        // project's own saved selection.
        const requested = window.flaskVariables?.launch?.overlay || "";
        const column = this.state.chooseColumn(this.ctx.dataset?.schema?.celltype, requested);
        this.render();
        if (column) await this.select(column, { persist: false });
    }

    // -- walking to a sibling sample (services/carryOver.js) ---------------

    /**
     * Which column the cells are coloured by.
     *
     * The column NAME travels because a cohort is usually annotated the same
     * way throughout -- the same clustering, the same phenotype call -- and
     * arriving at the next sample coloured by something else is the whole
     * complaint this feature answers. Nothing else does: the per-column
     * palettes, the hidden categories and the manual ranges are already stored
     * per column and per project, so this sample's own are loaded by
     * applyOrDefault before anything here runs.
     *
     * The display MODE is deliberately not captured. Core carries the Cells
     * control across for every plugin at once, and this panel writes that same
     * state from its own `plexora:cell-mode-changed` listener -- two writers
     * for one value, racing on arrival.
     */
    captureCarryState() {
        return this.state.column ? { column: this.state.column } : null;
    }

    /**
     * Colour by the same column here, if this sample has it.
     *
     * The guard is load-bearing rather than defensive: `select` on a column
     * the table does not have reaches the server, comes back 400, and leaves
     * the panel showing an error -- which is the wrong answer for a sample
     * that is simply annotated differently. Checked against the catalogue this
     * sample actually returned, and skipped with a sentence when it is absent.
     *
     * `persist: false` for the same reason applyOrDefault uses it: this is one
     * page view's arrangement, not a new saved choice for this project.
     */
    async applyCarryState(state) {
        const column = state && state.column;
        if (!column) return { skipped: [] };
        if (column === this.state.column) return { skipped: [] };
        const known = (this.state.descriptors || []).some((entry) => entry.name === column);
        if (!known) {
            return { skipped: [`Cell Explorer: no column "${column}" in this sample`] };
        }
        await this.select(column, { persist: false });
        return { skipped: [] };
    }

    /**
     * Called by toolLoader when this panel becomes the selected one.
     *
     * The colours are re-applied rather than merely redrawn because they are
     * cheap to rebuild and this is the one moment the panel and the picture are
     * guaranteed to agree. The layer itself survived being switched away from --
     * it kept its table and only stopped drawing -- so this costs a table
     * rebuild and no request at all.
     */
    onShow() {
        this.armKeys();
        this.restoreOpacity();
        this.restoreMode();
        this.recolor();
        this.annotationLayers?.setShown(true);
        this.render();
    }

    /** Called when another tool is opened over this one, or this one is closed.
     *
     *  Nothing to stand down -- this panel owns no viewer handlers and no
     *  document shortcuts. Core takes the cell layer away by itself. What is
     *  worth doing is writing out anything the debounce has not got to yet. */
    onHide() {
        this.disarmKeys();
        this.annotationLayers?.setShown(false);
        this.flushSave();
    }

    destroy() {
        this.disarmKeys();
        if (this._saveTimer) clearTimeout(this._saveTimer);
        this._saveTimer = null;
        // A frame scheduled from a change made on the way out would run against
        // a layer this plugin no longer owns.
        if (this._recolorFrame) cancelAnimationFrame(this._recolorFrame);
        this._recolorFrame = null;
        this.controller?.abort();
        this.controller = null;
        // Each of these parks an element on <body> that outlives this panel's
        // markup, so they are handed back explicitly rather than left to go
        // with the DOM the panel was rendered into. The ROI bridge holds two
        // window listeners on top of its card.
        this.legend?.destroy();
        this.variableSelect?.destroy();
        this.variableSelect = null;
        this.roiBridge?.destroy();
        this.roiBridge = null;
        this.analysisBridge?.destroy();
        this.analysisBridge = null;
        this.selectionLayer?.destroy();
        this.selectionLayer = null;
        this.annotationLayers?.destroy();
        this.annotationLayers = null;
        if (this._onEmbeddingAvailable) {
            window.removeEventListener("plexora:embedding-available", this._onEmbeddingAvailable);
        }
    }

    /**
     * "Embedding": the cells on a UMAP (or any embedding) in a window over the
     * tissue. An analysis plugin that has one for this project says so with
     * `plexora:embedding-available` (and the `data-plexora-embedding` mark on
     * <html>, for a panel opened after it spoke); the click is an event that
     * plugin answers. Cell Explorer names no plugin and calls no route.
     */
    bindEmbeddingButton() {
        const button = this.el("cell_explorer_open_embedding");
        if (!button) return;
        const project = this.ctx.datasource;
        const paint = () => {
            const mark = document.documentElement.dataset.plexoraEmbedding || "";
            button.hidden = !mark || (mark !== "1" && mark !== project);
        };
        this._onEmbeddingAvailable = () => paint();
        window.addEventListener("plexora:embedding-available", this._onEmbeddingAvailable);
        button.addEventListener("click", () => {
            window.PlexoraTelemetry?.use("explorer.plot.open");
            window.dispatchEvent(new CustomEvent("plexora:embedding-open", { detail: { project } }));
        });
        paint();
    }

    // -- selection ----------------------------------------------------------

    /**
     * Show a column.
     *
     * The generation is what makes rapid switching safe. Two selections in
     * flight can finish in either order, and the older one finishing last would
     * paint the previous variable's colours under the current variable's
     * legend. The outgoing request is aborted too, but an abort is best-effort
     * -- a response already on the wire still resolves, so the check on arrival
     * is the one that decides.
     */
    async select(column, { persist = true } = {}) {
        // Counted when a person chose it, not when a saved choice is restored;
        // never which column (optional telemetry).
        if (persist) window.PlexoraTelemetry?.use("explorer.column.select");
        const generation = this.state.nextGeneration();
        this.controller?.abort();
        this.controller = new AbortController();

        this.state.column = column;
        this.state.error = null;
        // The overlay goes rather than lingering at reduced opacity: a stale
        // picture that is still recognisable is worse than none, because there
        // is nothing to say it is stale.
        this.state.data = null;
        this.state.status = "loading";
        this.applyLUT(null);
        // Same reasoning one step earlier: with no values loaded there is
        // nothing to summarise a region by, so an open card goes with the
        // overlay rather than sitting there full of the old column's counts.
        this.roiBridge?.refreshOpenCard();
        this.render();

        if (persist) {
            // Only here, where a person chose it: a restored, carried-over or
            // notebook-requested column was not visited by anybody.
            this.state.markVisited(column);
            this.state.settings.selected = column;
            this.state.dirty = true;
            this.scheduleSave();
            // For a Guided Tutorial step waiting on a column being chosen
            // (plugins/cell_explorer/tutorials). That one was, never which.
            if (column) CellExplorerSidebarController.announce("plexora:cell-explorer-column", {});
        }
        if (!column) {
            this.state.status = "idle";
            this.render();
            return;
        }

        try {
            const data = await this.api.values(
                column, this.state.requestedKind(column), this.controller.signal);
            if (!this.state.isCurrent(generation)) return;
            this.state.data = data;
            this.state.status = "ready";
            this.recolor();
            // A region summary is a statement about THIS variable, so a card
            // left open across a switch has to be re-tallied rather than left
            // describing the column before it. Membership is untouched: the
            // shapes have not moved.
            this.roiBridge?.refreshOpenCard();
        } catch (error) {
            if (error.name === "AbortError" || !this.state.isCurrent(generation)) return;
            window.PlexoraErrors?.report(error, { component: "cell_explorer", action: "fetch" });
            this.state.status = "error";
            this.state.error = `Could not load "${column}".`;
        }
        this.render();
    }

    /**
     * Rebuild the lookup table and hand it to core. No request, no geometry --
     * and at most once per frame.
     *
     * The frame is what makes dragging a colour bearable. A native colour input
     * fires `input` continuously while the pointer moves around the OS picker,
     * tens of times a second, and each one of those would otherwise rebuild a
     * table with an entry per cell id and re-render every label tile on screen.
     * On a slide with a few hundred thousand cells the drag turns into a
     * slideshow that keeps painting long after the pointer has stopped.
     *
     * Coalescing costs nothing anywhere else: every caller here is a display
     * change whose result is a repaint, and a repaint cannot show more than one
     * state per frame however many times it is asked to.
     */
    recolor() {
        if (this._recolorFrame) return;
        this._recolorFrame = requestAnimationFrame(() => {
            this._recolorFrame = null;
            this.applyLUT(this.state.buildLUT());
            // Every hide, show, All/None and colour change funnels through here,
            // which makes it the one place an open region card can be kept
            // truthful: it reports the visible categories only, in their current
            // colours, so anything that changes either has to reach it.
            this.roiBridge?.refreshOpenCard();
        });
    }

    applyLUT(lut) {
        // A table handed over directly supersedes a pending rebuild. select()
        // clears the overlay this way, and a frame scheduled before it that
        // landed afterwards would paint the previous column's colours back on.
        if (this._recolorFrame) {
            cancelAnimationFrame(this._recolorFrame);
            this._recolorFrame = null;
        }
        if (this.selectionLayer) lut = this.selectionLayer.apply(lut);
        const viewer = this.ctx.viewer;
        if (!viewer?.setCellColorLUT) return;
        // Owner-gated on the other side. Being turned away is the correct
        // outcome when this tool is not the visible one -- see onShow, which is
        // where it is applied again.
        viewer.setCellColorLUT("cell_explorer", lut);
    }

    /**
     * Put the Cells control back where this project left it.
     *
     * Only when the user has not chosen a mode for THIS layer in this session.
     * Core turns a layer on when a colouring plugin activates
     * (viewerControls.enableCellLayer), and whatever the user has since chosen
     * outranks a stored preference -- so this fills in a gap rather than
     * overruling a decision.
     *
     * The question used to be asked of the control as a whole ("is anything
     * showing?"), which stopped being the right one the moment two plugins could
     * draw at once: another tool having turned the mask on is not a decision
     * about this layer, and it silently suppressed the restore every time.
     */
    restoreMode() {
        const controls = window.__plexora?.viewerControls;
        const layer = this.ctx.viewer?.getCellLayer?.("cell_explorer");
        const mode = this.state.settings.display.mode;
        if (!controls || !mode || mode === "none") return;
        if (layer ? layer.userMode : controls.mode !== "none") return;
        if (!controls.offeredModes()[mode]) return;
        controls.selectMode(mode);
    }

    /**
     * Put the shared opacity slider back where this project left it.
     *
     * Applied to this plugin's own layer by name, so it lands on the right one
     * whether or not this tool is the selected one at the time.
     */
    restoreOpacity() {
        const value = this.state.settings.display.opacity;
        if (!Number.isFinite(value)) return;
        this.ctx.viewer?.setLayerOpacity?.("cell_explorer", value);
        window.__plexora?.viewerControls?.paintLayerOpacity?.();
    }

    // -- panel --------------------------------------------------------------

    el(id) {
        return document.getElementById(id);
    }

    /**
     * The Colour-by control: core's searchable combobox in its button shape.
     *
     * A button rather than a field, for two reasons that happen to point the
     * same way. It is sized to the column name instead of to a text input, so
     * it can share its line with the two controls that act on the legend. And
     * the search lives inside the menu it opens, where somebody looking for a
     * search box will look -- a field that doubles as the value display gives
     * no sign at all that it can be typed into.
     *
     * Every metadata column is in the list -- the server stopped deciding which
     * ones were worth offering (see variables.eligible_columns). The dot marks
     * the columns somebody has picked in this project before, so a wide table
     * shows at a glance which of its columns have already been looked at.
     */
    bindVariablePicker() {
        const mount = this.el("cell_explorer_variable");
        if (!mount) return;
        this.variableSelect = new SearchableSelect(mount, {
            options: [],
            value: "",
            trigger: "button",
            emptyLabel: "Choose a column",
            searchPlaceholder: "Search metadata...",
            ariaLabel: "Overlay column",
            emptyText: "No columns match",
            describeOption: (name) => this.describeColumn(name),
            getIndicator: (name) => (this.state.hasVisited(name) ? "Coloured by before" : ""),
            onChange: (name) => this.select(name || null),
        });
    }

    /** The hint shown beside a column name in the dropdown. */
    describeColumn(name) {
        const descriptor = this.state.descriptor(name);
        if (!descriptor) return "";
        if (descriptor.kind === "continuous") return "numeric";
        // Not in the file: derived by a plugin (QC's status), read live.
        const from = descriptor.derived
            ? `from ${String(descriptor.provider || "a plugin").toUpperCase()} · ` : "";
        return `${from}${descriptor.n_categories || 0} categories`;
    }

    /** QC's calls moved: the derived columns' levels and values are stale.
     *  Re-read the catalogue, and the column on screen when it is one. */
    async onQcChanged(event) {
        const datasource = event?.detail?.datasource;
        if (datasource && this.ctx.datasource && datasource !== this.ctx.datasource) return;
        if (!(this.state.descriptors || []).some((d) => d.derived)
            && !this.state.descriptor(this.state.column)?.derived) return;
        try {
            const catalogue = await this.api.variables();
            this.state.descriptors = catalogue.variables || this.state.descriptors;
        } catch (error) {
            return;
        }
        this.render();
        const column = this.state.column;
        if (column && this.state.descriptor(column)?.derived) {
            this.api.forget?.(column);
            await this.select(column, { persist: false });
        }
    }

    bindLegendControls() {
        const search = this.el("cell_explorer_search");
        search?.addEventListener("input", () => this.applyFilter(search.value));
        search?.addEventListener("keydown", (event) => {
            if (event.key !== "Escape") return;
            // Consumed: the same key closes things further out (a swatch
            // popover, a menu), and one press should not do two of them.
            event.preventDefault();
            event.stopPropagation();
            this.closeSearch({ refocus: true });
        });
        this.el("cell_explorer_search_toggle")?.addEventListener("click", () => {
            if (this.isSearchOpen()) this.closeSearch();
            else this.openSearch();
        });
        this.el("cell_explorer_search_clear")?.addEventListener("click", () => {
            if (!search) return;
            search.value = "";
            this.applyFilter("");
            search.focus();
        });

        // Show all / Hide all, as one delegated handler over the pair. Clicking
        // the lit one is a no-op rather than a toggle: these say which state the
        // legend is in, and clicking "Show all" while everything already shows
        // should not hide everything. Both act on every category, filtered out
        // of the list or not -- the filter narrows what is listed, never what
        // a command reaches.
        this.el("cell_explorer_visibility")?.addEventListener("click", (event) => {
            const button = event.target.closest?.("[data-visibility]");
            if (!button || !this.state.column) return;
            const hide = button.dataset.visibility === "none";
            if (this.state.visibilityState(this.state.column) === button.dataset.visibility) return;
            this.state.setAllHidden(this.state.column, hide);
            this.recolor();
            this.render();
            this.scheduleSave();
            CellExplorerSidebarController.announce("plexora:cell-explorer-visibility", { hidden: hide });
        });
    }

    // -- the category filter --------------------------------------------------

    isSearchOpen() {
        return this._searchOpen;
    }

    openSearch() {
        this.paintSearch(true);
        // Straight away, not after the reveal: the field is live the moment it
        // stops being inert, and the first keystroke should not be lost to an
        // animation.
        this.el("cell_explorer_search")?.focus();
    }

    /**
     * Fold the filter away, and drop what was typed in it.
     *
     * Clearing is not optional. A filter left applied behind a closed field is
     * a list with rows missing and nothing on screen to say why -- the compact
     * layout this returns to has no room to admit it is narrowed.
     */
    closeSearch({ refocus = false } = {}) {
        // Focus still in the field is focus in a field that is about to be
        // inert, and a browser only moves it off at its next repaint -- or, in
        // a WebKit shell where clicking a button does not take focus, not at
        // all. Until it goes, every key counts as typing and Z / X are dead.
        const within = this.el("cell_explorer_search_row")?.contains?.(document.activeElement);
        if (within) refocus = true;
        this.paintSearch(false);
        const search = this.el("cell_explorer_search");
        if (search?.value) {
            search.value = "";
            this.applyFilter("");
        }
        // Escape leaves focus where the field was opened from, rather than on
        // <body> -- a keyboard user would otherwise start again from the top.
        if (refocus) this.el("cell_explorer_search_toggle")?.focus();
    }

    /**
     * The field takes the counts' place on the summary line.
     *
     * A class rather than `hidden`, because the swap is animated
     * (.cex-category-controls.is-searching) and `display: none` cannot be. So
     * what `hidden` used to do for free is done here by hand: the folded field
     * is inert, out of the Tab order and the accessibility tree, and the counts
     * leave the tree while the field covers them.
     */
    paintSearch(open) {
        this._searchOpen = open;
        this.el("cell_explorer_category_controls")?.classList.toggle("is-searching", open);
        const row = this.el("cell_explorer_search_row");
        if (row) row.inert = !open;
        this.el("cell_explorer_summary")?.setAttribute("aria-hidden", open ? "true" : "false");
        const toggle = this.el("cell_explorer_search_toggle");
        if (!toggle) return;
        toggle.classList.toggle("is-active", open);
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        // Inside the open field it is the way to fold it again.
        toggle.title = open ? "Close filter" : "Filter categories";
    }

    applyFilter(text) {
        // Filters the legend only. Which cells are drawn does not change --
        // typing "T" must not hide the macrophages.
        this.legend.setFilter(text);
        const clear = this.el("cell_explorer_search_clear");
        if (clear) clear.hidden = !text;
        this.renderLegend();
    }

    // -- stepping through the columns (Z / X) -----------------------------------

    armKeys() {
        if (this._keysArmed) return;
        this._keysArmed = true;
        document.addEventListener("keydown", this._onKeyDown);
    }

    disarmKeys() {
        if (!this._keysArmed) return;
        this._keysArmed = false;
        document.removeEventListener("keydown", this._onKeyDown);
    }

    /** Whether a bare Z / X is meant for this panel. Thresholding asks the
     *  same questions of the same two keys (gatingSidebarController.js). */
    acceptsKeys(event) {
        if (!this._keysArmed) return false;
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return false;
        // The category filter is an INPUT: typing "x" into it filters.
        const typing = window.PlexoraShortcuts?.isTyping
            ? window.PlexoraShortcuts.isTyping()
            : (() => {
                const active = document.activeElement;
                const tag = active && active.tagName;
                return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT"
                    || Boolean(active && active.isContentEditable);
            })();
        if (typing) return false;
        // <dialog> traps focus but not keystrokes.
        if (window.PlexoraConfirm?.modalOpen?.()) return false;
        if (document.querySelector("dialog[open]")) return false;
        // The SELECTED tool's: open beside ROI is not enough, or both halves
        // of the pair would answer.
        const loader = window.PlexoraToolLoader;
        if (loader && typeof loader.activeTool === "function"
            && loader.activeTool() !== "cell_explorer") {
            return false;
        }
        return true;
    }

    onColumnKey(event) {
        const raw = event.key || "";
        const delta = CellExplorerSidebarController.COLUMN_KEYS[
            raw.length === 1 ? raw.toLowerCase() : ""];
        if (!delta) return;
        if (!this.acceptsKeys(event)) return;
        // Only when it did something: at the end of the list the key is free.
        if (this.stepColumn(delta)) event.preventDefault();
    }

    /** Every column in the order the dropdown lists them (renderVariablePicker). */
    columnNames() {
        return this.state.descriptors.map((descriptor) => descriptor.name);
    }

    /**
     * Colour by the column `delta` places along the dropdown's own list, exactly
     * as picking it there would -- Thresholding's next marker, for the overlay.
     * With none chosen, X starts at the top and Z does nothing; at either end
     * the step stops rather than wrapping, as Thresholding's does. True when it
     * moved.
     *
     * A run of presses is safe: each select() supersedes the one before it, and
     * a column already seen comes out of the cache (see select()).
     */
    stepColumn(delta) {
        const names = this.columnNames();
        const at = names.indexOf(this.state.column);
        const next = names[at + delta];
        if (at + delta < 0 || next === undefined) return false;
        this.select(next);
        return true;
    }

    /** The footer's Previous / Next, each greyed out where stepColumn would
     *  not move: at the first column, at the last, and Previous with none
     *  chosen. */
    paintColumnSteps() {
        const footer = this.el("cell_explorer_footer");
        if (!footer) return;
        const names = this.columnNames();
        const at = names.indexOf(this.state.column);
        footer.querySelectorAll("[data-column-step]").forEach((button) => {
            const to = at + Number(button.dataset.columnStep);
            button.disabled = to < 0 || to >= names.length;
        });
    }

    bindOverride() {
        this.el("cell_explorer_override")?.addEventListener("click", (event) => {
            const button = event.target.closest?.("[data-kind]");
            if (!button || button.disabled) return;
            const column = this.state.column;
            const descriptor = this.state.descriptor(column);
            if (!descriptor) return;
            const kind = button.dataset.kind;
            this.state.setOverride(column, kind === descriptor.kind ? null : kind);
            // No cache flush: the cache key carries the kind, so the two
            // encodings of one column are separate entries and flipping back
            // and forth is free after the first of each.
            this.select(column);
        });
    }

    render() {
        // First, because it can take the whole panel over: there is nothing
        // useful to choose a colour-by column for until the mask this project
        // draws cells on exists.
        if (this.renderMaskWait()) return;

        // The two blocks the wait may have taken away that nothing further down
        // owns. Everything else in PANEL_BLOCKS has its visibility decided
        // below, or by renderStatus/renderOverride.
        const toolbar = this.el("cell_explorer_toolbar");
        if (toolbar) toolbar.hidden = false;
        const launch = this.el("cell_explorer_roi_launch");
        if (launch) launch.hidden = false;
        // Z / X step the column, numeric or not, so the footer is there
        // whenever there is a column to step to -- and stays put while one
        // loads, so a run of X presses does not chase a moving target.
        const footer = this.el("cell_explorer_footer");
        if (footer) footer.hidden = this.state.descriptors.length === 0;
        this.paintColumnSteps();

        this.renderVariablePicker();
        this.renderStatus();
        this.renderOverride();

        const column = this.state.column;
        const kind = column ? this.state.kindFor(column) : null;
        const legend = this.el("cell_explorer_legend_section");
        const continuous = this.el("cell_explorer_continuous");
        const ready = this.state.status === "ready" && Boolean(column);
        const categorical = ready && kind === "categorical";

        if (legend) legend.hidden = !categorical;
        if (continuous) continuous.hidden = !(ready && kind === "continuous");
        // The summary line -- the count, the filter, Show all / Hide all -- is
        // all about the list, so it comes and goes with it rather than staying
        // behind as controls with nothing to act on.
        const categoryControls = this.el("cell_explorer_category_controls");
        if (categoryControls) categoryControls.hidden = !categorical;
        this.annotationLayers?.render(ready ? this.state.descriptor(column) : null);

        if (!ready) return;
        if (kind === "categorical") {
            this.renderLegend();
        } else {
            this.continuous.render(
                this.state.current,
                this.state.continuous(column),
                this.state.domainFor(column),
                this.state.isAutoRange(column),
            );
        }
    }

    /**
     * The whole panel, replaced by "the mask is still being made".
     *
     * Only while a mask genuinely IS on its way -- `pending` is a live getter
     * over the config core rewrites when the job lands, so this stops being true
     * on its own. Never for a project that simply has no mask: that one has
     * nothing to wait for and is handled by the "nothing to draw these on"
     * state above.
     *
     * Everything else is hidden rather than left visible behind the wait,
     * because a colour-by control that recolours a picture nobody can see is an
     * invitation to make a choice with no feedback. The panel comes back whole
     * the moment the mask lands or the user asks for centroids instead.
     *
     * @returns whether the wait took the panel over.
     */
    renderMaskWait() {
        const wait = this.el("cell_explorer_mask_wait");
        if (!wait) return false;
        const waiting = Boolean(this.ctx.dataset?.segmentation?.pending)
            && !this._maskSkipped
            && this.state.descriptors.length > 0;

        wait.hidden = !waiting;
        // Blocks named by id rather than a wrapper hidden as one: the panel is a
        // flat list, and wrapping every block inside a new element for the sake
        // of one state would change the markup everything else is written
        // against. Only the hiding is done here -- render() decides what each
        // block should be when the wait is over.
        if (waiting) {
            for (const id of CellExplorerSidebarController.PANEL_BLOCKS) {
                const block = this.el(id);
                if (block) block.hidden = true;
            }
            this.renderMaskProgress();
            return true;
        }
        return false;
    }

    renderMaskProgress() {
        const bar = this.el("cell_explorer_mask_wait_bar");
        const percent = this._maskProgress.progress;
        if (bar) {
            // No reading yet, or a job that reports none: a full-width bar at low
            // opacity says "working" without claiming a position it does not
            // know. See the .is-indeterminate rule.
            const known = Number.isFinite(percent);
            bar.classList.toggle("is-indeterminate", !known);
            bar.style.width = known ? `${Math.min(100, Math.max(0, percent))}%` : "100%";
        }
        const message = this.el("cell_explorer_mask_wait_message");
        if (message) {
            message.textContent = this._maskProgress.message
                || "Converting segmentation mask…";
        }
        // Offered only where there is something to fall back TO. On a project
        // with no coordinates the choice does not exist, and a button that
        // cannot do anything is worse than no button at all.
        const skip = this.el("cell_explorer_mask_wait_skip");
        if (skip) skip.hidden = !this.state.canDraw.centroids;
    }

    renderLegend() {
        const column = this.state.column;
        if (!column) return;
        this.legend.render(this.state.current, this.state.categorical(column));
        this.renderSummary();
        this.renderVisibilityState();
    }

    /**
     * "4 categories · 201.7K cells", from the same descriptor the rows are
     * built from, so the line and the list can never disagree.
     *
     * Categories are the column's real values; cells that have none are a row
     * of the list (Unassigned) but not a category, and are counted among the
     * cells. Always the whole column: while a filter narrows the list, its
     * field is what covers this line.
     */
    renderSummary() {
        const descriptor = this.state.current;
        const categories = this.el("cell_explorer_summary_categories");
        const cells = this.el("cell_explorer_summary_cells");
        if (!descriptor || !categories || !cells) return;
        const levels = descriptor.categories || [];
        const total = levels.length;
        const missing = Number(descriptor.n_missing) || 0;
        const n = Number.isFinite(descriptor.n) ? descriptor.n
            : levels.reduce((sum, level) => sum + (Number(level.count) || 0), missing);
        const noun = total === 1 ? "category" : "categories";
        categories.textContent = `${total.toLocaleString()} ${noun}`;
        cells.textContent = `· ${CellExplorerLegend.formatCount(n)} cells`;
        const summary = this.el("cell_explorer_summary");
        if (summary) {
            summary.title = `${total.toLocaleString()} ${noun}, ${n.toLocaleString()} cells`
                + (missing ? ` (${missing.toLocaleString()} with no value)` : "");
        }
    }

    /** Which of Show all / Hide all the legend is currently in, or neither. */
    renderVisibilityState() {
        const group = this.el("cell_explorer_visibility");
        if (!group) return;
        const state = this.state.visibilityState(this.state.column);
        group.querySelectorAll("[data-visibility]").forEach((button) => {
            const on = button.dataset.visibility === state;
            button.classList.toggle("is-active", on);
            button.setAttribute("aria-checked", on ? "true" : "false");
        });
    }

    renderVariablePicker() {
        if (!this.variableSelect) return;
        // Every column, in the table's own order. The combobox does the
        // filtering itself, so this is set once per catalogue rather than
        // rebuilt per keystroke.
        this.variableSelect.setOptions(
            this.state.descriptors.map((descriptor) => descriptor.name));
        this.variableSelect.setValue(this.state.column || "");
    }

    renderStatus() {
        const status = this.el("cell_explorer_status");
        const empty = this.el("cell_explorer_empty");
        const nothing = this.el("cell_explorer_nowhere");
        if (empty) empty.hidden = this.state.descriptors.length > 0;

        // The state where the tool cannot work at all: cells to colour, and
        // nowhere to draw them. Distinct from having no metadata, and the fix
        // is different -- this one is a file, that one is the column screen.
        const canDraw = this.state.canDraw.segmentation || this.state.canDraw.centroids;
        if (nothing) nothing.hidden = canDraw || this.state.descriptors.length === 0;

        if (!status) return;
        const descriptor = this.state.current;
        if (this.state.error) {
            status.textContent = this.state.error;
        } else if (this.state.status === "loading") {
            status.textContent = `Loading ${this.state.column}...`;
        } else if (this.ctx.dataset?.segmentation?.pending) {
            // Reached only once the wait screen has been dismissed, or was never
            // shown: it hides this line along with the rest of the panel. So
            // whatever is drawing now is standing in for a mask still on its way,
            // and this is where the panel keeps saying so.
            status.textContent = "Preparing the segmentation mask...";
        } else if (descriptor?.notice === "high_cardinality") {
            // The count itself is on the summary line now (and "many_categories"
            // said nothing else, so it says nothing). What is worth a line of
            // its own is what to do about more colours than an eye can tell
            // apart.
            status.textContent = "Too many to tell apart by colour; filter or hide some.";
        } else if (this.state.readOnly) {
            status.textContent = "These settings were saved by a newer version of "
                + "Plexora, so changes here are not being saved.";
        } else {
            status.textContent = "";
        }
        status.hidden = !status.textContent;
    }

    renderOverride() {
        const section = this.el("cell_explorer_override");
        if (!section) return;
        const descriptor = this.state.current;
        // Shown only where the inference was a guess. An override on every
        // variable is noise on the ninety percent that were never in doubt.
        section.hidden = !descriptor?.ambiguous;
        if (section.hidden) return;
        const active = this.state.kindFor(this.state.column);
        section.querySelectorAll("[data-kind]").forEach((button) => {
            const on = button.dataset.kind === active;
            button.classList.toggle("is-active", on);
            button.setAttribute("aria-checked", on ? "true" : "false");
        });
    }

    // -- persistence --------------------------------------------------------

    /**
     * Write after a pause, and only for a committed change.
     *
     * Every caller here is a decision that has landed -- a colour chosen, a
     * category hidden, a slider released. The opacity slider's own drag never
     * reaches this: core fires the event it saves from once, on release.
     */
    scheduleSave() {
        if (this.state.readOnly) return;
        this.state.dirty = true;
        if (this._saveTimer) clearTimeout(this._saveTimer);
        this._saveTimer = setTimeout(() => this.persistIfNeeded(),
            CellExplorerSidebarController.AUTOSAVE_MS);
    }

    flushSave() {
        if (this._saveTimer) clearTimeout(this._saveTimer);
        this._saveTimer = null;
        return this.persistIfNeeded();
    }

    async persistIfNeeded() {
        if (!this.state.dirty || this.state.readOnly) return;
        if (this._saving) return this._saving;
        this.state.dirty = false;

        this._saving = (async () => {
            try {
                const result = await this.api.save(
                    this.state.revision, this.state.toSettings());
                if (result.conflict) {
                    // Another tab wrote first. Theirs is taken rather than
                    // overwritten -- both sides hold a full copy, and clobbering
                    // silently reverts every change made in the other one.
                    console.info("Cell Explorer: settings changed in another session");
                    const fresh = await this.api.state();
                    this.state.adopt(fresh);
                    this.recolor();
                    this.render();
                    return;
                }
                this.state.revision = result.revision;
            } catch (error) {
                console.error("Cell Explorer: could not save settings", error);
                // Put it back, so the next committed change tries again.
                this.state.dirty = true;
            } finally {
                this._saving = null;
            }
        })();
        return this._saving;
    }
}


if (window.Plexora) {
    window.Plexora.registerPlugin({
        name: "cell_explorer",
        help: {
            summary: "Colour every cell by a column of the cell table, such as a "
                + "phenotype, a cluster or a marker's expression, and look at the "
                + "tissue through that map.",
            notes: [
                "Click a row to show or hide that category, or its swatch to change "
                    + "its colour. Show all and Hide all act on every category.",
                "Z and X step to the previous or next overlay column, in the order "
                    + "the dropdown lists them.",
                "The magnifying glass filters the list without hiding anything on the "
                    + "image.",
                "Overlay ROI opens ROI beside this card: rest the pointer on a region to "
                    + "see its cells broken down by the column on screen.",
            ],
            shortcuts: [
                { keys: "Z", label: "Previous overlay column" },
                { keys: "X", label: "Next overlay column" },
                { keys: "Esc", label: "Close the category filter" },
            ],
            docs: "plugins/cell-explorer",
        },
        ownsCellLayer: true,
        /**
         * Filled, not outlines. This tool gives every cell a colour that means
         * something, and an outline shows that colour in a one-pixel ring
         * around tissue that is still the tissue's own colour -- at any zoom
         * where more than a few hundred cells are on screen, the phenotype map
         * this plugin exists to draw is simply not legible. Opacity is the
         * control for seeing the tissue through it.
         *
         * Core falls back to outlines by itself when the mask was stored
         * already reduced to boundaries, so this is a preference and not an
         * assumption about the file.
         */
        preferredCellMode: "filled",
        /**
         * The selection-provider shape core expects from whoever holds the cell
         * layer. Cell Explorer answers "nothing" to all three on purpose: that
         * interface is about GATING -- which cells to draw at all, and the
         * shader's colour-coded range table. This plugin decides what colour a
         * cell is, through setCellColorLUT, which is a different channel
         * entirely. Answering otherwise would put an empty gate on the layer and
         * hide every cell.
         */
        createInstance() {
            return {
                getSelectedIds: async () => new Set(),
                supportsColorCoding: () => false,
                getColorCodedRanges: () => ({}),
            };
        },
        createSidebarController(ctx) {
            return new CellExplorerSidebarController(ctx);
        },
    });
}


/**
 * Guided Tutorials (docs/internal/TUTORIALS.md, plugins/cell_explorer/tutorials):
 * `cell_explorer.legend` is whichever of the two legends is on screen -- the
 * category list, or the bar of a number column. The panel's static controls
 * carry `data-guide` in panel.html instead. Through `PlexoraGuideReady`, since
 * guide.js is deferred and this script is not.
 */
if (typeof window !== "undefined" && typeof document !== "undefined") {
    const shownById = (id) => {
        const node = document.getElementById(id);
        return node && !node.hidden ? node : null;
    };
    const anchors = {
        "cell_explorer.legend": () => shownById("cell_explorer_legend_section")
            || shownById("cell_explorer_continuous"),
    };
    (window.PlexoraGuideReady = window.PlexoraGuideReady || []).push((guide) => guide.anchors("*", anchors));
}
