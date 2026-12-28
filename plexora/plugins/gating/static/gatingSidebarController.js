/**
 * @class GatingSidebarController - gating module's sidebar extension: gate-marker
 * selection, threshold slider/distribution plot, and "Save Gates to AnnData". Composed
 * against the core ViewerSidebar's public API rather than being part of it -- see
 * setGateMarker() below for the one confirmed cross-wire (mirroring the active gate
 * marker into channel slot 1 via sidebar.setSlotMarker()), which stays an explicit,
 * opportunistic call from the gating side into a stable core API, not the reverse.
 *
 * Registered with the core sidebar via ViewerSidebar#registerModule() -- see
 * pluginRegistry.js's `createSidebarController(ctx)` hook and its call site in main.js.
 */

// Datasource kinds whose gates can be written back to the source file, i.e.
// those backed by an AnnData group: an .h5ad, or the one table a SpatialData
// import selected out of its .zarr store. Must stay in step with the same
// check in the gating plugin's routes.py. CSV has nowhere to write to.
const SAVEABLE_SOURCE_TYPES = ["anndata", "spatialdata"];

// Z and X walk the marker list: side by side under the left hand while the
// right is on the slider. Bare letters nothing else binds -- ROI takes
// V/P/F/R, viewerControls T, the dataset nav B/N, and OpenSeadragon pans on
// W/A/S/D once the canvas has focus.
const MARKER_KEYS = { z: -1, x: 1 };

// How far, in px either side, a threshold line on the distribution plot can
// be taken hold of from. A 2px line is a 2px target otherwise; this is the
// slider thumb's own 12px, split across the line.
const GATE_LINE_GRIP = 6;

// The states an automatic gate is written in for review (the server's
// schemas.REVIEW_WRITE_STATES), and the methods whose gate is the user's,
// whatever an earlier session's provenance row still says.
const GATE_REVIEW_STATES = ["manual_review_recommended", "not_binary", "insufficient_information"];
const GATE_USER_METHODS = ["manual", "imported", "rolled_back"];
// Whether selecting an automatic gate switches on the channels it was decided
// with (the AI evidence row's eye), and whether that row's list is folded:
// per-browser choices, on and open unless changed.
const GATE_REVIEW_CHANNELS_KEY = "plexora.gating.reviewChannels";
const GATE_REVIEW_FOLDED_KEY = "plexora.gating.reviewEvidenceFolded";
// The sparkle of the header's AI button (index.html `plx-ai-spark`), for the
// AI Notes button under the gate.
const GATE_AI_SPARK = '<svg class="gate-ai-spark" viewBox="0 0 24 24" aria-hidden="true" focusable="false">'
    + '<path fill="currentColor" d="M11 3c.5 4.6 3.4 7.5 8 8-4.6.5-7.5 3.4-8 8-.5-4.6-3.4-7.5-8-8 '
    + '4.6-.5 7.5-3.4 8-8z"/><path fill="currentColor" d="M19 1.5c.2 1.7 1.1 2.6 2.8 2.8-1.7.2-2.6 '
    + '1.1-2.8 2.8-.2-1.7-1.1-2.6-2.8-2.8 1.7-.2 2.6-1.1 2.8-2.8z"/></svg>';

/**
 * What the person just did in this panel, said on window for whoever listens
 * (a Guided Tutorial's step waits on these: plugins/gating/tutorials/). Only
 * the person's own acts: a pick or a step of the marker, a gate let go of,
 * Auto. An agent moving the panel, a restore or a reload says nothing.
 */
function gatingAnnounce(name, detail = {}) {
    if (typeof CustomEvent !== "function") return;
    window.dispatchEvent?.(new CustomEvent(`plexora:gating-${name}`, { detail }));
}

class GatingSidebarController {
    constructor(ctx) {
        this.ctx = ctx;
        this.sidebar = ctx.sidebar;
        this.gatingList = ctx.moduleInstance;
        // The list's Load Gates (its file input, its drop target and the drop
        // router's `upload_gates`) hands the file's rows to this panel, which
        // owns the gate on screen and its save -- see loadGates.
        if (this.gatingList) this.gatingList.panel = this;
        this.dataLayer = ctx.dataLayer;
        this.api = new GatingApi(ctx);
        this.eventHandler = ctx.eventHandler;
        this.config = ctx.config;
        this.gateMarker = null;
        this.gateSlider = null;
        this.gateMarkerSelect = null;
        this.gateMarkerChangeTimer = null;
        this._saveGatingTimer = null;
        this._gatingSaveChain = null;
        this.gateDistributionScale = null;
        //: fullChannelName -> the gate that was on screen when Auto Threshold
        //: was pressed for it, or absent once it has been put back.
        //:
        //: Per MARKER and not per control, because the control is one slider
        //: shown for whichever marker is selected: keeping a single pending
        //: revert on `this` would offer, on marker B, to restore a range
        //: belonging to marker A. Never persisted -- it is an undo of the last
        //: press, not part of the gate.
        this.preAutoGates = new Map();
        //: True while the GMM fit for the current marker is in flight.
        this.autoBusy = false;
        //: `[{code, message}]` from core -- every way this project's table,
        //: mask and image fail to describe the same sample. Null until the
        //: one request lands; an empty array is the answer "they agree".
        this.consistency = null;
        //: What the last Fix found when it applied nothing ("already lines
        //: up", "nothing tried fits"), drawn as one more note; and whether a
        //: Fix or Undo is in flight, so a second click waits for the first.
        this.consistencyNotice = null;
        this.correctingTable = false;
        //: Memo for `markersShareTheImageVocabulary()`.
        this.markersAreChannels = null;
        //: marker -> {method, status, confidence, ...}: where each gate came
        //: from (automatic gating's provenance). Empty until the one request
        //: lands, and it only ever adds a line under the gate and a clause to
        //: the marker list's tooltips.
        this.provenance = {};
        //: {fullName, stored} while an agent's candidate gate is shown on the
        //: slider (gatingAgentBridge.js preview_gate) -- never saved: see
        //: persistGatingList. Cleared by anything the user does to the gate.
        this.agentPreview = null;
        //: The saved gates could not be read when the panel opened (fetchSaved):
        //: nothing is saved until they are (readSavedBeforeSave).
        this._savedUnread = false;
        //: Whether Z/X are listening. On while the panel is shown, off once
        //: it is put away (onHide) or unloaded (the cleanup below).
        this._keysArmed = false;
        this._onKeyDown = (event) => this.onMarkerKey(event);
        //: A threshold line being dragged on the distribution plot:
        //: {which, origin, moved}, or null. See onGripDown.
        this._plotDrag = null;
        //: Redraws the plot when the slider's track changes size -- the plot's
        //: x axis IS the track, so the two have to be measured together.
        this._plotResize = null;
        this._plotRedrawFrame = 0;
        //: The contrast slider over the viewer (GateContrastControl below).
        this.contrast = null;
        //: An automatic gate under review: the channels it was decided with,
        //: beside the marker (gatingReviewChannels.js), and the agent's notes
        //: over the viewer (gatingReviewNotes.js). Built at setup().
        this.reviewChannels = null;
        this.reviewNotes = null;
        //: The AI evidence row's chips, by channel: {chip, picker}, kept
        //: across repaints so a colour picker open on one is not torn down
        //: under the user (paintReviewEvidence).
        this._evidenceChips = new Map();
        //: The channels the panel opens on are still to be put up
        //: (stageChannels): once per load of the tool, at its first show with
        //: a marker chosen.
        this._stagePending = true;
        //: The marker stageChannels put in slot 2, until the user picks one:
        //: a marker the restore selects after it (a carried one) goes there
        //: too. Null otherwise.
        this._stagedMarker = null;
        //: Review keys (marker @ session) whose notes the user dismissed, for
        //: the life of the page.
        this._reviewDismissed = new Set();
        //: The newest provenance request: an older answer landing late is dropped.
        this._provenanceSeq = 0;
        //: The card's second mode (gatingClassifier.js), built at setup().
        this.classifier = null;
        //: A z-stack with a 3-D mask: the plane or the slab around it on screen,
        //: and the plane's cells under the histogram (gatingPlanes.js). Null
        //: otherwise -- a 2-D project's panel is exactly what it was.
        this.planes = null;
        //: Whether the panel is on screen (between onShow and onHide). Kept
        //: here, not only in the contrast control, because on a reload the
        //: tool loader shows the restored panel BEFORE setup() has built that
        //: control -- and a show nobody remembered left it hidden for good.
        this._shown = false;
        //: Set while a routed page (Settings, Figures) covers the viewer: the
        //: onShow that follows is the viewer coming back, not the panel being
        //: opened, and leaves the view as the user had it.
        this._viewerCovered = false;
        //: Cleared again once the viewer is back: toolLoader's listener, added
        //: at start-up, has called onShow by then, and a panel that was folded
        //: meanwhile gets no onShow to clear it.
        this._onViewerHidden = () => { this._viewerCovered = true; };
        this._onViewerShown = () => { this._viewerCovered = false; };
        //: The count under the plot follows the gate the layer drew.
        this._onCellGate = (event) => {
            if ((event.detail || {}).layer === this.layerName()) this.paintGateCount();
        };
        this.ctx.onCleanup?.(() => {
            window.removeEventListener("plexora:viewer-hidden", this._onViewerHidden);
            window.removeEventListener("plexora:viewer-shown", this._onViewerShown);
            window.removeEventListener("plexora:cell-gate-changed", this._onCellGate);
            this.disarmKeys();
            this._plotResize?.disconnect?.();
            window.cancelAnimationFrame?.(this._plotRedrawFrame);
            this.contrast?.dispose();
            this.reviewChannels?.release();
            this.reviewChannels?.dispose();
            this.reviewNotes?.dispose();
            this._evidenceChips.forEach(({ picker }) => picker?.destroy?.());
            this._evidenceChips.clear();
        });
    }

    // Called once from ViewerSidebar#init(), before the saved-state restore below.
    setup() {
        this.populateGateSelect();
        this.bindSaveToAnndata();

        // NO CLOSE OF ITS OWN. This panel used to open with a heading carrying
        // the tool's name and an X, directly under core's card header carrying
        // the same name and an X of its own -- and the two X's did different
        // things. Putting the tool away is the card's chevron, the Tools row
        // and the chord, all of which still land on hideToolPanel() and leave
        // this controller and its DOM alive, so reopening in the same session
        // is instant. The card's X is the one that unloads outright. See
        // views/toolLoader.js.

        // Auto Threshold, and afterwards the way back from it. A 20px muted
        // glyph at the end of the slider's own line rather than the full-width
        // button it was -- the same control the image channel's contrast window
        // ends with, down to the class (`.slider-auto-button` in main.css).
        const gateAuto = document.getElementById("gate_auto_button");
        gateAuto.addEventListener("click", () => this.onAutoClick());
        this.syncAutoButton();
        // Beside it, Clear: this marker back to never gated (onClearClick).
        document.getElementById("gate_clear_button")
            ?.addEventListener("click", () => this.onClearClick());
        // The whole-tool line's overflow: Clear all gates (onClearAllClick).
        const more = document.getElementById("gating_more_button");
        more?.addEventListener("click", (event) => {
            event.stopPropagation();
            window.PlexoraMenu?.open(more, [{
                label: "Save gate version",
                title: "Keep the gates as they stand. Download Gates and Save Gates to Source "
                    + "File carry every version kept, the latest first in use",
                onSelect: () => this.onSaveVersionClick(),
            }, {
                label: "Clear all gates…",
                title: "Every marker back to never gated: its full range, and no record of who set it",
                onSelect: () => this.onClearAllClick(),
            }, ...this.markerMenuItems(), ...(this.propagation?.in_dataset ? [{ separator: true }, {
                // Propagate gates (server/propagate.py), on an image in a dataset only.
                label: "Propagate gates",
                checkbox: true,
                checked: Boolean(this.propagation.enabled),
                title: "Carries the latest gate you set to images not gated yet. A gate you set on an image stays.",
                onSelect: () => this.setPropagate(!this.propagation.enabled),
            }] : [])]);
        });

        // The card's second mode, the Single Cell Classifier
        // (gatingClassifier.js): its rows, its click on the image, its calls.
        if (typeof GateClassifierControl === "function") {
            this.classifier = new GateClassifierControl(this);
            this.classifier.init();
            // A panel restored on reload was shown before this line ran.
            if (this._shown) this.classifier.show();
        }

        // The contrast of the marker being gated, over the viewer, under the
        // "Toggle selected cells" caption. Built lazily on first show; it
        // holds no window of its own -- see GateContrastControl.
        this.contrast = new GateContrastControl(this);
        // A panel restored on reload was shown before this line ran.
        if (this._shown) this.contrast.show();

        // An automatic gate under review: its channels beside the marker and
        // the agent's notes over the viewer, both from the gate's provenance.
        if (typeof GateReviewChannels === "function") this.reviewChannels = new GateReviewChannels(this);
        if (typeof GateReviewNotes === "function") this.reviewNotes = new GateReviewNotes(this);
        // The AI evidence row: the eye keeps the channels off, the chevron folds the list.
        document.getElementById("gate_ai_evidence_toggle")?.addEventListener("click", () => {
            this.setReviewChannelsEnabled(!this.reviewChannelsEnabled());
        });
        document.getElementById("gate_ai_evidence_fold")?.addEventListener("click", () => {
            this.setReviewEvidenceFolded(!this.reviewEvidenceFolded());
        });

        // Gating a z-stack plane by plane (gatingPlanes.js): built only where
        // there are whole cells in depth -- a 3-D mask -- to step through.
        if (typeof GatePlaneControl === "function" && GatePlaneControl.applies(this.ctx)) {
            this.planes = new GatePlaneControl(this);
            this.planes.init();
            // A panel restored on reload was opened before this line ran.
            if (this._shown) this.planes.enterSlab();
        }

        // One request, not awaited: the panel is usable while it is in flight
        // and the notes appear under the plot when it lands. Nothing below
        // this line depends on the answer.
        this.loadConsistency();
        this.loadProvenance();
        document.getElementById("gate_provenance")?.addEventListener("click", (event) => {
            const button = event.target.closest?.("[data-gate-status]");
            if (button) this.onStatusClick(button.dataset.gateStatus);
            if (event.target.closest?.("[data-ai-notes]")) this.reviewNotes?.reopen();
        });

        // The two step buttons in the plot's corner (gating/panel.html). On
        // the plot rather than on each button: the plot is redrawn under
        // them, and only its SVG is replaced -- see drawGateDistribution.
        // After a click the arrow keys carry on from there, as they would on
        // the handle itself: see onNudgeKey.
        const plot = document.getElementById("gate_distribution_plot");
        plot?.addEventListener("click", (event) => this.onNudgeClick(event));
        plot?.addEventListener("keydown", (event) => this.onNudgeKey(event));

        // The footer's Z and X are buttons too (gating/panel.html): a click
        // steps the marker as the key does, and the button for a step off
        // either end of the list is greyed out (paintMarkerSteps).
        document.getElementById("gate_panel_footer")?.addEventListener("click", (event) => {
            const button = event.target.closest?.("[data-marker-step]");
            if (button && !button.disabled) this.stepMarker(Number(button.dataset.markerStep));
        });

        // Whether the next onShow is the panel opening (see _viewerCovered).
        window.addEventListener("plexora:viewer-hidden", this._onViewerHidden);
        window.addEventListener("plexora:viewer-shown", this._onViewerShown);
        window.addEventListener("plexora:cell-gate-changed", this._onCellGate);

        // No resize listener. d3-simple-slider had to be handed a width in
        // pixels and rebuilt whenever the sidebar changed size; a
        // PlexoraSlider is a flex row that lays itself out.
    }

    // Called by toolLoader.js right after unhiding the panel (both on first lazy
    // load and on every reopen). The distribution plot measures its own width
    // via getBoundingClientRect(), which returns 0 while the panel is
    // display:none -- redraw it now that it is actually visible so it does not
    // render collapsed to zero width. The slider no longer measures anything.
    onShow() {
        this.drawGateDistribution();
        this.paintConsistency();
        this.armKeys();
        this._shown = true;
        this.contrast?.show();
        this.classifier?.show();
        // Opening the panel on a z-stack shows the slab around the plane.
        if (!this._viewerCovered) this.planes?.enterSlab();
        this._viewerCovered = false;
        // The tool's first show: slot 1 the first channel, slot 2 the marker.
        this.stageChannels();
        this.syncReview();
    }

    /**
     * The channels the panel starts on, whatever was on screen before: slot 1
     * the image's first channel in the palette's first colour (blue), slot 2
     * the marker being gated in its second (red). Every other slot is left as
     * it is.
     *
     * Once per load of the tool, at its first show with a marker chosen --
     * which is after the saved channels are on screen (viewerSidebar.init
     * restores them before any module's gates), so this lands on top of them,
     * and a reopened panel keeps what the user did since. Not while an agent
     * holds the view: it set the view up itself, and its lease gives the
     * user's back. Not on a sample walked onto with Prev/Next either
     * (services/carryOver.js): the channels on screen are the ones the user
     * had on the last sample, in the colours they gave them, the gated
     * marker's among them -- the start would put the palette over them.
     */
    stageChannels() {
        if (!this._stagePending || !this._shown || !this.gateMarker) return;
        const sidebar = this.sidebar;
        if (!sidebar || !Array.isArray(sidebar.channelSlots) || !sidebar.channelSlots.length) return;
        this._stagePending = false;
        if (window.PlexoraAgentBridge?.hasLease?.()) return;
        if (sidebar.channelsCarried) return;
        const isChannel = (name) => Boolean(name)
            && Boolean(this.ctx.dataset?.image?.has?.(this.dataLayer.getFullChannelName(name)));
        while (sidebar.channelSlots.length < 2) {
            const used = sidebar.channelSlots.filter((slot) => slot.name).map((slot) => slot.name);
            if (!sidebar.createAdditionalSlot?.(used)) break;
        }
        const put = (index, name) => {
            const slot = sidebar.channelSlots[index];
            if (!slot) return false;
            // A review's slot showing it goes back first: the move below would
            // switch it off, which reads as the user's.
            this.reviewChannels?.releaseChannel(name);
            sidebar.setSlotMarker(index, name, { keepColor: true, enable: true, reveal: true });
            const hex = sidebar.getDefaultColor?.(index)?.hex;
            if (hex) {
                // The palette's colour, not one the user chose.
                slot.userColorChanged = false;
                sidebar.setSlotColor(index, hex, false);
            }
            return true;
        };
        const first = (sidebar.columns || [])[0];
        const marker = this.gateMarker;
        if (first !== marker && isChannel(first)) put(0, first);
        if (isChannel(marker) && put(1, marker)) this._stagedMarker = marker;
        this.contrast?.sync();
    }

    // Called by toolLoader.js when the panel is put away, and when a routed
    // page (Settings, Figures) covers the viewer. The keys belong to the panel
    // on screen, not to one somewhere behind.
    onHide() {
        this.disarmKeys();
        this._shown = false;
        this.contrast?.hide();
        this.classifier?.hide();
        // The review's channels are the panel's: put back while it is away.
        this.reviewChannels?.release();
        this.reviewNotes?.hide();
    }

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

    /** Whether a bare Z/X is meant for this panel. */
    acceptsKeys(event) {
        if (!this._keysArmed) return false;
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return false;
        // The marker search box is an INPUT: typing "x" into it searches.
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
        // The SELECTED tool's, the way ROI decides: open-but-unselected is not
        // enough, or both halves of a coexisting pair would answer.
        const loader = window.PlexoraToolLoader;
        if (loader && typeof loader.activeTool === "function" && loader.activeTool() !== "gating") {
            return false;
        }
        return true;
    }

    /**
     * Move the selected marker `delta` places along the dropdown's own list,
     * exactly as picking it there would. Clamps at both ends. True when it
     * moved.
     */
    stepMarker(delta) {
        const names = this.getGateMarkerNames();
        // -1 with nothing selected, so X picks the first marker.
        const at = names.indexOf(this.gateMarker);
        const next = names[at + delta];
        if (at + delta < 0 || next === undefined) return false;
        // A pick from the dropdown still waiting on its timer would land after
        // this and undo it.
        window.clearTimeout(this.gateMarkerChangeTimer);
        this.setGateMarker(next);
        gatingAnnounce("marker-changed", { marker: next, how: "step" });
        return true;
    }

    /** The footer's Previous / Next, each disabled where stepMarker would
     *  not move: at the first marker, at the last, and Previous with none
     *  selected. */
    paintMarkerSteps() {
        const names = this.getGateMarkerNames();
        const at = names.indexOf(this.gateMarker);
        for (const button of document.querySelectorAll("#gate_panel_footer [data-marker-step]")) {
            const to = at + Number(button.dataset.markerStep);
            button.disabled = to < 0 || to >= names.length;
        }
    }

    onMarkerKey(event) {
        const raw = event.key || "";
        const delta = MARKER_KEYS[raw.length === 1 ? raw.toLowerCase() : ""];
        if (!delta) return;
        if (!this.acceptsKeys(event)) return;
        // Only when it did something: at the end of the list the key is free.
        if (this.stepMarker(delta)) event.preventDefault();
    }

    // ViewerSidebar#init() restore-flow hooks (see registerModule()'s doc comment).
    async fetchSaved() {
        // Propagate gates first, so what it carries here is read with the rest.
        this.paintPropagate(await this.api.propagate());
        const rows = await this.api.getSavedGatingList();
        // undefined is a read that failed, not "nothing saved" (see
        // getSavedGatingList). The list this panel then holds is the default
        // one, not the sample's, and must not be saved over the real gates.
        this._savedUnread = rows === undefined;
        return rows;
    }

    async applyOrDefault(savedGating) {
        if (savedGating && savedGating.length) {
            this.applySavedGating(savedGating);
            return;
        }
        // No gates saved in Plexora's own DB yet -- for an AnnData-backed
        // datasource, check whether adata.uns[table_name] already has gates
        // from outside Plexora (e.g. set on the source file before import)
        // before falling back to a blank default marker. Wrapped: unlike
        // the old fully-synchronous version, a rejected fetch here (network
        // hiccup, stale-cached dataLayer.js missing the method, unexpected
        // response shape) must still fall through to the default marker
        // below -- not leave the sidebar with nothing selected at all.
        if (SAVEABLE_SOURCE_TYPES.includes(this.ctx.dataset?.table?.sourceKind)) {
            try {
                const gates = await this.api.getGatesFromAnndata();
                if (gates && Object.keys(gates).length) {
                    this.applyAnndataGates(gates);
                    return;
                }
            } catch (error) {
                console.error("Error loading gates from AnnData", error);
            }
        }
        this.setDefaultGateMarker();
    }

    // Seeds gating_channels with previously-saved AnnData gates (lower bound
    // only -- see anndata_gates.load_gates_from_anndata) so the marker
    // dropdown's gated indicator and slider reflect prior work done outside
    // Plexora as soon as the tool opens. Each channel's own current max
    // stands in for the missing upper bound. Marker selection still defers
    // to the normal default -- if that default happens to be a gated
    // channel its slider already reflects the loaded value; other gated
    // channels show via the dropdown's gated-indicator dot until picked.
    applyAnndataGates(gates) {
        for (const [channel, lowerBound] of Object.entries(gates)) {
            const range = this.getGateRange(channel);
            this.gatingList.gating_channels[channel] = [lowerBound, range[1]];
        }
        this.setDefaultGateMarker();
    }

    /**
     * The marker a sample with no saved gates opens on.
     *
     * Mirrored into channel slot 1 like any pick -- EXCEPT on a sample the
     * user has just walked onto with channels carried from the last one
     * (services/carryOver.js). There slot 1 already holds the carried
     * arrangement, and this default runs before the carried marker is
     * re-selected, so mirroring it would overwrite a channel the user chose
     * with one nobody did -- and schedule a channel-list save on a sample the
     * user has not edited. applyCarryState then selects the carried marker
     * with syncSlot: false for the same reason.
     */
    setDefaultGateMarker() {
        const names = this.getGateMarkerNames();
        const carried = window.PlexoraCarryOver?.current?.()?.components?.channels?.entries;
        this.setGateMarker(names[1] || names[0], {
            enableSlot: false,
            syncSlot: !(Array.isArray(carried) && carried.length),
        });
    }

    // -- Propagate gates (server/propagate.py) ---------------------------------

    /**
     * Propagate gates' state for the header menu's switch (shown on an image in
     * a dataset only), and a quiet word when gates were carried here: which
     * markers, from which image. `state`: the propagate route's answer, or
     * null when it failed (the switch then stays out of the menu).
     */
    paintPropagate(state) {
        this.propagation = state || null;
        const applied = Object.entries(state?.applied || {});
        if (applied.length) {
            window.PlexoraToast?.show?.({
                title: applied.length === 1 ? "Gate carried over" : `${applied.length} gates carried over`,
                note: "The latest set in this dataset. Fine-tune here; it becomes this image's own.",
                lines: applied.map(([marker, from]) => `${marker} from ${from}`),
            });
        }
    }

    /** The menu's switch: set for the dataset; turned on, this image takes its carried gates now. */
    async setPropagate(enabled) {
        const state = await this.api.propagate(enabled);
        if (!state) return;
        this.paintPropagate(state);
        if (Object.keys(state.applied || {}).length) await this.reloadFromServer();
    }

    persistIfNeeded(hadSaved) {
        if (!hadSaved && !this._savedUnread) this.persistGatingList();
    }

    /**
     * Before the first save on a panel whose saved gates could not be read
     * when it opened: read them again. Still unreadable, nothing is saved --
     * the list here is the default one, and a save with no revision would
     * replace every stored gate with it. Read and empty, the list is this
     * sample's to save. Read with gates in it, they go on the panel in place
     * of the defaults, and this save is dropped; the panel stays unread
     * until they are on it (reloadFromServer clears the flag), since the read
     * just made set the revision a save would name. Saves waiting at once
     * share the one read.
     *
     * @returns whether the save may go ahead.
     */
    readSavedBeforeSave() {
        if (this._savedReread) return this._savedReread;
        this._savedReread = (async () => {
            const rows = await this.api.getSavedGatingList();
            if (rows === null || (Array.isArray(rows) && !rows.length)) {
                this._savedUnread = false;
                return true;
            }
            if (!Array.isArray(rows)) return false;
            if (await this.reloadFromServer(rows)) {
                window.PlexoraToast?.show?.({
                    title: "Saved gates loaded",
                    note: "They could not be read when the panel opened. Make the last change again.",
                    lines: [],
                });
            }
            return false;
        })().finally(() => { this._savedReread = null; });
        return this._savedReread;
    }

    // -- walking to a sibling sample (services/carryOver.js) ---------------

    /**
     * The marker, and nothing else.
     *
     * WHICH marker somebody is gating is a question about the experiment --
     * "where is SOX10 in this cohort" -- and it is the same question on the
     * next sample. The THRESHOLD is not: 5.8 is a reading off this image's
     * intensity distribution, and carrying it to the next sample would be
     * asserting a measurement nobody made. So the number stays behind, and
     * applyCarryState below picks up whatever THIS sample has recorded for the
     * same marker, or its own full range if it has none.
     */
    captureCarryState() {
        if (!this.gateMarker) return null;
        // The mode travels with the marker; a classifier's examples and calls
        // are this sample's own and never do.
        return this.classifier?.isOn()
            ? { marker: this.gateMarker, mode: "classifier" } : { marker: this.gateMarker };
    }

    /**
     * Select the same marker on this sample, at this sample's own numbers.
     *
     * Runs after applyOrDefault, so `gating_channels` already holds whatever
     * gates THIS project has saved. `force` because the guard at the top of
     * setGateMarker makes a same-name re-select a no-op, and the default
     * marker chosen a moment ago may well be the carried one -- in which case
     * nothing would be re-derived and the panel would keep the default's
     * slider. `syncSlot: false` because mirroring the marker into channel slot
     * 1 would overwrite a channel the carried arrangement just put there, and
     * would schedule a channel-list save on a sample the user has not edited;
     * applySavedGating passes the same pair for the same reason.
     */
    applyCarryState(state) {
        const marker = state && state.marker;
        if (!marker) return { skipped: [] };
        if (!this.getGateMarkerNames().includes(marker)) {
            return { skipped: [`Thresholding: ${marker} is not a marker in this sample`] };
        }
        this.setGateMarker(marker, { force: true, syncSlot: false, enableSlot: false });
        if (state.mode === "classifier") this.classifier?.setMode("classifier");
        return { skipped: [] };
    }

    // Wires the "Save Gates to AnnData" button/panel (adata.uns[table_name],
    // lower gate bound only, one column per image -- see anndata_gates.py).
    // Only meaningful for AnnData-backed datasources. The gates payload is
    // computed fresh from getCustomGatedChannels() at click time -- not from
    // the persisted GatingList row -- so every marker the user has actually
    // gated is included, not just whichever one is currently on screen.
    bindSaveToAnndata() {
        const button = document.getElementById("save_gates_anndata_button");
        const panel = document.getElementById("gating_save_anndata_panel");
        const confirmButton = document.getElementById("save_anndata_confirm");
        const cancelButton = document.getElementById("save_anndata_cancel");
        const exitButton = document.getElementById("save_anndata_exit");
        const tableNameInput = document.getElementById("save_anndata_table_name");
        const status = document.getElementById("save_anndata_status");

        if (SAVEABLE_SOURCE_TYPES.includes(this.ctx.dataset?.table?.sourceKind)) {
            button.hidden = false;
        }

        // One way in, several ways out. The panel opens over the bottom of a
        // scrolling sidebar, so its dismiss control has to be visible from the
        // moment it opens rather than below the fold with the action row -- and
        // once a save has succeeded "Cancel" reads like it would undo it.
        const closePanel = () => {
            panel.hidden = true;
            cancelButton.textContent = "Cancel";
        };

        button.addEventListener("click", () => {
            status.textContent = "";
            status.className = "";
            cancelButton.textContent = "Cancel";
            panel.hidden = !panel.hidden;
        });

        cancelButton.addEventListener("click", closePanel);
        exitButton.addEventListener("click", closePanel);

        panel.addEventListener("keydown", (event) => {
            if (event.key === "Escape") {
                event.stopPropagation();
                closePanel();
            }
        });

        confirmButton.addEventListener("click", async () => {
            confirmButton.disabled = true;
            status.className = "";
            status.textContent = "Saving...";
            try {
                // The server derives gates from the persisted GatingList row
                // (the DB), not from anything sent here -- flush the current
                // in-memory state first so a gate set moments ago (still
                // inside the 400ms autosave debounce) isn't missed.
                // Not when the saved gates were never read: that list is the
                // default one, and the DB already holds the real gates.
                if (!this._savedUnread) {
                    await this.api.saveGatingList(this.gatingList.gating_channels, this.gatingList.selections);
                }
                const result = await this.saveWithImageId(tableNameInput.value.trim() || "gates");
                status.className = "success";
                status.textContent = `Saved column "${result.image_id}" (${result.n_active_gates} markers).`;
                // Nothing left to cancel -- the write already happened.
                cancelButton.textContent = "Close";
            } catch (error) {
                status.className = "error";
                status.textContent = error.message || "Failed to save gates to AnnData";
            } finally {
                confirmButton.disabled = false;
            }
        });
    }

    /**
     * Save, asking the host for an image-id column if the project has not
     * recorded one.
     *
     * This plugin declares `role:image_id` as an optional requirement, so core
     * owns collecting and storing it -- one column name, asked once, and every
     * other plugin then finds it already answered. The panel used to carry its
     * own free-text box defaulting to the literal "imageid", which asked the
     * user for something the host already had a place to keep.
     */
    async saveWithImageId(tableName) {
        try {
            return await this.api.saveGatesToAnndata(tableName);
        } catch (error) {
            if (!/image ID column/i.test(error.message || "")) throw error;
            const collected = await this.ctx.requirements.require(["role:image_id"]);
            if (!collected) throw error;
            return this.api.saveGatesToAnndata(tableName);
        }
    }

    populateGateSelect() {
        const names = this.getGateMarkerNames();
        const mount = document.getElementById("gate_marker_select");
        if (!this.gateMarkerSelect) {
            this.gateMarkerSelect = new SearchableSelect(mount, {
                options: names,
                value: this.gateMarker || "",
                placeholder: "Search markers…",
                getIndicator: (name) => this.describeGateIndicator(name),
                onChange: (name) => {
                    window.clearTimeout(this.gateMarkerChangeTimer);
                    this.gateMarkerChangeTimer = window.setTimeout(() => {
                        this.setGateMarker(name);
                        gatingAnnounce("marker-changed", { marker: name, how: "pick" });
                    }, 0);
                },
            });
        } else {
            this.gateMarkerSelect.setOptions(names);
        }
        this.paintMarkerSteps();
    }

    getGateMarkerNames() {
        // sidebar.columns is the image channel list -- gate-able markers are
        // the feature table's own columns (e.g. adata.var_names), which are
        // frequently a different set of strings entirely. CSVGatingList holds
        // exactly that list (see its init, which takes the project's recorded
        // marker/metadata split off ctx.dataset), so reuse it here rather than
        // deriving a second answer that could disagree with the sliders.
        return [...this.gatingList.columns];
    }

    setGateMarker(name, options = {}) {
        if (!name) return;
        if (name === this.gateMarker && !options.force) return;
        const enableSlot = options.enableSlot !== false;
        const previous = this.gateMarker;
        this.gateMarker = name;
        if (this.gateMarkerSelect) {
            this.gateMarkerSelect.setValue(name);
        }
        this.paintMarkerSteps();
        this.ensureGateSelection(name);
        this.syncGateSlider();
        // The pending revert is the previous marker's, not this one's -- see
        // preAutoGates.
        this.syncAutoButton();
        this.drawGateDistribution();
        this.paintConsistency();
        this.paintProvenance();
        this.paintQcNote();
        this.paintGateCount();
        // The plane on screen's cells, read for this marker.
        this.planes?.follow();
        // The classifier's examples and calls for this marker, in that mode.
        this.classifier?.follow(name);
        // Gating always works off the feature-table column (ensureGateSelection
        // above), independent of the image -- a gate marker is very often not
        // an image channel at all (adata.var_names vs. the image's channel
        // names are frequently different strings/lengths). Only mirror the
        // marker into a rendering slot when its name genuinely matches a real
        // image channel; otherwise leave the channel section untouched and let
        // the user find and enable the right channel themselves to verify the
        // gate visually. The correct check is against the image channel
        // vocabulary (imageChannels, keyed by full channel name -> tile
        // index), not the marker vocabulary.
        const hasMatchingImageChannel = this.ctx.dataset.image.has(this.dataLayer.getFullChannelName(name));
        // Slot 2 still showing the marker stageChannels put there, and no
        // pick of the user's since: a marker the restore selects after it
        // (a carried one, the saved list's active one) takes its place, as
        // the panel's start would have put it.
        const staged = options.syncSlot === false && options.persist !== false
            && this._stagedMarker !== null && this._stagedMarker === previous
            && this.sidebar.channelSlots?.[1]?.name === previous;
        if (options.syncSlot !== false) this._stagedMarker = null;
        if ((options.syncSlot !== false || staged) && hasMatchingImageChannel) {
            // A slot the last marker's review switched on for this channel is
            // put back first: the mirror switches every other slot showing it
            // off, which would read as the user switching it off.
            this.reviewChannels?.releaseChannel(name);
            const enable = staged || enableSlot;
            this.sidebar.setSlotMarker(1, name, { keepColor: true, enable, reveal: enable });
            if (staged) this._stagedMarker = name;
        }
        // The panel's first marker: slot 1 the first channel, slot 2 this one.
        this.stageChannels();
        // After the mirror above, which may just have put this marker on
        // screen: the viewer's contrast slider is always the gated marker's.
        this.contrast?.sync();
        // The review follows the marker the user picks, and the one saved
        // gates put on the panel (a load, an agent's gates taken on, a run
        // handed back) -- a review that only came on at the next pick or
        // reopen was the evidence row sitting idle after a run. An agent
        // moving the panel switches nothing on; the last marker's channels go
        // back unless the agent holds the view (core puts the slots back then).
        const leased = Boolean(window.PlexoraAgentBridge?.hasLease?.());
        if (options.persist !== false && (options.syncSlot !== false || !leased)) {
            this.syncReview();
        } else if (previous !== name) {
            if (!leased) this.reviewChannels?.release();
            this.reviewNotes?.hide();
            this.paintReviewEvidence();
        }
        // `persist: false`: an agent moving the panel (gatingAgentBridge.js),
        // which is not the user choosing a marker to save.
        if (options.persist !== false) this.scheduleSaveGating();
    }

    ensureGateSelection(name) {
        this.agentPreview = null;
        const fullName = this.dataLayer.getFullChannelName(name);
        const range = this.gatingList.gating_channels[fullName] || this.getGateRange(name);
        this.gatingList.selections = {};
        this.gatingList.gating_channels[fullName] = range;
        this.gatingList.selections[fullName] = range;
        this.updateGateReadout(range);
        this.eventHandler.trigger(CSVGatingList.events.GATING_BRUSH_MOVE, this.gatingList.selections);
        this.eventHandler.trigger(CSVGatingList.events.SELECTION_CHANGED, this.gatingList.selections);
    }

    /**
     * The gate, built once and afterwards only told things.
     *
     * The d3 slider this replaced was torn down and rebuilt on every marker
     * change, every resize and every reopen of the panel, because it was handed
     * a width in pixels and drew an SVG at it. Changing markers is now a change
     * of domain -- `setBounds`, in place -- and the control the user is holding
     * is never replaced under their finger.
     *
     * The step is the grid `normalizeGateRange` rounds onto, so a handle cannot
     * land between two gates the rest of the plugin can express.
     */
    syncGateSlider() {
        if (!this.gateMarker) return;
        const target = document.getElementById("gate_slider");
        if (!target) return;
        const range = this.getGateRange(this.gateMarker);
        const values = this.gatingList.gating_channels[this.dataLayer.getFullChannelName(this.gateMarker)] || range;
        const step = Math.pow(10, -this.dataLayer.gateDecimals(range));
        if (this.gateSlider) {
            this.gateSlider.setBounds({ min: range[0], max: range[1], step });
            this.gateSlider.set([...values], { silent: true });
            this.sizeGateFields(range, values);
            this.syncNudgeButtons();
            return;
        }
        this.gateSlider = new PlexoraSlider(target, {
            mode: "range", min: range[0], max: range[1], step,
            low: values[0], high: values[1],
            // Read live rather than captured, because the precision belongs to
            // the MARKER and the marker changes under this control: a gate on
            // raw counts wants whole numbers where one on a log-transformed
            // copy of the same data wants two decimals. `setBounds` has no
            // `decimals`, and it does not need one -- supplying `format` makes
            // the slider and its two boxes ask this on every write.
            format: (value) => this.formatGate(value),
            // What the two boxes say at rest: two decimals at most. Clicking
            // one shows every decimal the gate holds, and the gate itself is
            // never rounded to this -- see formatGateShort.
            display: (value) => this.formatGateShort(value),
            fieldIds: { low: "gate_min_value", high: "gate_max_value" },
            ariaLabels: ["Gate lower threshold", "Gate upper threshold"],
            // Inline, at the two ends of the track they name. They used to take
            // a row of their own above it (`fieldsSlot`), which cost a line to
            // say what four characters say -- see gating/panel.html.
            // The viewer's own accent, as everything else on this panel is. It
            // was `--accent-gate`, an orange that predates gating becoming a
            // plugin and reads as a second chrome colour beside the cyan
            // handles two panels up -- DESIGN.md retires it by name.
            accent: "var(--accent-channel)",
            // Per tick: a brush move, which repaints the cells already on
            // screen. On release: the selection change, which is what the rest
            // of the app acts on, and the 400ms save.
            onInput: (value) => this.setGateRange(value, CSVGatingList.events.GATING_BRUSH_MOVE),
            onChange: (value) => this.setGateRange(value, CSVGatingList.events.SELECTION_CHANGED),
        });
        this.sizeGateFields(range, values);
        this.observeTrack();
        this.syncNudgeButtons();
    }

    /**
     * Redraw the distribution whenever the slider's track changes size.
     *
     * The plot's x axis is measured off the track (drawGateDistribution), and
     * the track is a flex item between two number boxes: it moves when the
     * sidebar is resized, when a marker with wider numbers is picked, and
     * while a box is being typed into and has widened to show every decimal.
     * Each of those would otherwise leave the lines standing beside the
     * handles they belong over.
     */
    observeTrack() {
        const track = this.gateSlider?.nodes?.track;
        if (!track || this._plotResize || typeof ResizeObserver === "undefined") return;
        this._plotResize = new ResizeObserver(() => this.schedulePlotRedraw());
        this._plotResize.observe(track);
    }

    /** One redraw per frame, and none under a hand dragging a line: the
     *  release redraws, and rebuilding the SVG mid-drag would drop the grip. */
    schedulePlotRedraw() {
        if (this._plotRedrawFrame) return;
        this._plotRedrawFrame = window.requestAnimationFrame(() => {
            this._plotRedrawFrame = 0;
            if (this._plotDrag) {
                this._plotDrag.redraw = true;
                return;
            }
            this.drawGateDistribution();
        });
    }

    /** This marker's precision: enough decimals for ~200 steps across its own
     *  observed range, which is the same grid `normalizeGateRange` rounds onto
     *  and the step the handles move by. */
    gateDecimals() {
        return this.dataLayer.gateDecimals(this.getGateRange(this.gateMarker));
    }

    /** The marker's precision as a floor, and the value's own where it has
     *  more: a gate typed as 7.42 on a whole-number marker reads 7.42. This is
     *  the gate in full -- what a clicked box shows and what is saved. */
    formatGate(value) {
        const number = Number.parseFloat(value || 0);
        return number.toFixed(this.dataLayer.gateValueDecimals(
            this.getGateRange(this.gateMarker), number));
    }

    /**
     * The gate as the box shows it at rest: `formatGate`, capped at two
     * decimals. 7.428173 reads 7.43; a whole-number marker's 7 still reads 7.
     *
     * Display only. The slider hands this to its boxes as `display`, which
     * they use while unfocused and never for the value they hold, emit or
     * commit -- so a gate typed to six decimals is gated, saved and exported
     * at six, and clicking the box shows all six again.
     */
    formatGateShort(value) {
        const number = Number.parseFloat(value || 0);
        return number.toFixed(Math.min(2, this.dataLayer.gateValueDecimals(
            this.getGateRange(this.gateMarker), number)));
    }

    /**
     * How wide the two inline numbers are: the characters this marker's domain
     * can actually produce, in `ch` over a tabular-nums face.
     *
     * Fixed for the marker rather than fitted to the text, for the reason
     * viewerSidebar's `sizeRangeFields` is: a width that tracked the content
     * would resize the box, and so the track between the boxes, on the tick of
     * a drag where 9.99 becomes 10.00 -- the handle would slide out from under
     * the pointer.
     */
    sizeGateFields(range, values = []) {
        // What the boxes show at rest, which is at most two decimals
        // (formatGateShort). A box being typed into widens itself to what it
        // holds and gives the width back on blur -- PlexoraSlider's
        // `display` -- so a gate typed to six decimals needs no room here.
        const widest = Math.max(...[...range, ...values]
            .map((end) => this.formatGateShort(end).length));
        this.gateSlider?.el?.style?.setProperty(
            "--plx-number-width", `calc(${Math.max(3, widest)}ch + 8px)`);
    }

    /** `quiet`: not counted as a brush or a commit (an agent's look playing
     *  a frame at a time, gatingAgentShow.js). `counted: false`: a gate that
     *  Auto, Restore previous or Failed stain put there, each counted as
     *  itself. */
    setGateRange(values, eventName, { quiet = false, exact = false, counted = true } = {}) {
        this.agentPreview = null;
        const fullName = this.dataLayer.getFullChannelName(this.gateMarker);
        // `exact`: the values as given, off the slider's grid -- an empty gate
        // at the column's maximum, which rounding would open by a step.
        const normalized = exact ? [...values]
            : this.normalizeGateRange(values, this.getGateRange(this.gateMarker));
        this.gatingList.gating_channels[fullName] = normalized;
        this.gatingList.selections = {};
        this.gatingList.selections[fullName] = normalized;
        this.updateGateReadout(normalized);
        this.updateGateThresholdLines(normalized);
        this.eventHandler.trigger(eventName, this.gatingList.selections);
        this.planes?.paintReadout();
        // Counted, never with the marker or the values (optional telemetry).
        // A drag is one adjustment, however many ticks it had.
        if (!quiet && counted) {
            if (eventName === CSVGatingList.events.SELECTION_CHANGED) {
                window.PlexoraTelemetry?.use("gating.gate.commit");
            } else {
                window.PlexoraTelemetry?.useOnce("gating.gate.adjust");
            }
        }
        if (eventName === CSVGatingList.events.SELECTION_CHANGED) {
            this.sizeGateFields(this.getGateRange(this.gateMarker), normalized);
            this.scheduleSaveGating();
            if (!quiet) gatingAnnounce("gate-changed", { marker: this.gateMarker });
        }
    }

    /**
     * The one action on the threshold line: Auto, and then the way back from it.
     *
     * Auto is destructive. It replaces whatever gate is on screen, and on a
     * marker somebody has already set by eye -- or copied off a paper, or
     * carried over from another sample -- that gate is the only copy of a
     * number they cannot get back by pressing Auto again. So the exact pair is
     * taken down before the fit runs, and the button turns into the way back
     * to it. Same bargain the channel contrast window strikes, and deliberately
     * the same glyphs (see viewerSidebar's onSlotAutoClick).
     *
     * Revert is not a mode: it puts back two numbers and nothing else.
     *
     * The pending revert survives a drag, and survives switching markers away
     * and back, because it is held per marker. Clearing it on the first tick of
     * a drag would swap the icon out from under the pointer and would mean that
     * nudging the auto gate by a handle's width silently threw away the gate
     * the user was nudging it back towards.
     */
    async onAutoClick() {
        if (!this.gateMarker || this.autoBusy) return;
        const fullName = this.dataLayer.getFullChannelName(this.gateMarker);
        if (this.preAutoGates.has(fullName)) {
            this.revertGate(fullName);
            return;
        }
        // What the two numbers read right now, which is what Auto is about to
        // overwrite.
        const before = [...(this.gatingList.gating_channels[fullName]
            || this.getGateRange(this.gateMarker))];
        this.autoBusy = true;
        this.syncAutoButton();
        try {
            await this.autoGate();
        } finally {
            this.autoBusy = false;
            // A fit that never landed -- no GMM for the marker, or the marker
            // changed under it -- leaves the gate where it was, and a Revert
            // icon offering to restore the range already on screen would be a
            // button that does nothing.
            const now = this.gatingList.gating_channels[fullName] || before;
            if (now[0] !== before[0] || now[1] !== before[1]) {
                this.preAutoGates.set(fullName, before);
                gatingAnnounce("auto", { marker: this.gateMarker });
            }
            this.syncAutoButton();
        }
    }

    /** Put back the gate that was on screen when Auto was pressed. */
    revertGate(fullName) {
        const before = this.preAutoGates.get(fullName);
        if (!before) return;
        this.preAutoGates.delete(fullName);
        window.PlexoraTelemetry?.friction("gating.auto.run", "undo");
        this.setGateRange(before, CSVGatingList.events.SELECTION_CHANGED, { counted: false });
        this.updateGateReadout(before);
        this.syncAutoButton();
    }

    /**
     * Clear: the marker on screen back to the state it had before anyone
     * gated it -- its full range, and its provenance row gone
     * from the project's store (`/clear_gates`). Not asked first: it is one
     * marker, and Auto puts a gate back in a click.
     */
    async onClearClick() {
        if (!this.gateMarker) return;
        await this.clearGates([this.gateMarker]);
    }

    /**
     * Save gate version (the action line's overflow): the gates as they stand,
     * kept. A save still waiting on its debounce goes first, so the version is
     * what the panel shows.
     */
    async onSaveVersionClick() {
        window.clearTimeout(this._saveGatingTimer);
        this._saveGatingTimer = null;
        let answer;
        try {
            await (this._gatingSaveChain || Promise.resolve());
            await this.persistGatingList();
            answer = await this.api.saveVersion();
        } catch (error) {
            window.PlexoraToast?.show?.({ title: "Could not save a gate version",
                                         note: String(error.message || error), lines: [] });
            return;
        }
        const kept = `${answer.n_versions} ${answer.n_versions === 1 ? "version" : "versions"} `
            + "kept. Download Gates and Save Gates to Source File include every one.";
        window.PlexoraToast?.show?.(!answer.saved
            ? { title: "No gate to keep", note: "Gate a marker first.", lines: [] }
            : answer.new
            ? { title: `Gate version ${answer.version} saved`, note: kept, lines: [] }
            : { title: `Already kept as version ${answer.version}`, note: kept, lines: [] });
    }

    /** Clear all gates (the action line's overflow), asked first. */
    async onClearAllClick() {
        const gated = this.getGateMarkerNames().filter((name) => this.hasCustomGate(name)
            || (this.provenance && this.provenance[name]));
        const body = "Every marker goes back to never gated: its full range, with the "
            + "record of who set it removed. "
            + (gated.length
                ? `${gated.length} ${gated.length === 1 ? "marker has" : "markers have"} a gate now. `
                : "")
            + "A locked gate is kept.";
        const dialog = window.PlexoraConfirm;
        const ok = dialog && typeof dialog.ask === "function"
            ? await dialog.ask({ title: "Clear all gates?", body, confirm: "Clear all",
                                 cancel: "Cancel", danger: true })
            : window.confirm?.(`Clear all gates?\n\n${body}`);
        if (!ok) return;
        await this.clearGates(null);
    }

    /**
     * Clear `markers` (every marker when null) on the server, then take the
     * stored list back. A save still waiting on its debounce goes first: the
     * list is saved whole, and one landing after the clear would write the
     * old gates straight back over it.
     */
    async clearGates(markers) {
        if (this.clearing) return;
        this.clearing = true;
        const button = document.getElementById("gate_clear_button");
        if (button) button.disabled = true;
        try {
            window.clearTimeout(this._saveGatingTimer);
            this._saveGatingTimer = null;
            await (this._gatingSaveChain || Promise.resolve());
            await this.persistGatingList();
            const answer = await this.api.clearGates(markers);
            (answer.cleared || []).forEach((name) => {
                this.preAutoGates.delete(this.dataLayer.getFullChannelName(name));
            });
            await this.reloadFromServer();
            this.syncAutoButton();
            const kept = Object.keys(answer.kept || {});
            if (markers === null) {
                const n = (answer.cleared || []).length;
                window.PlexoraToast?.show?.({
                    title: `Cleared ${n} ${n === 1 ? "gate" : "gates"}`,
                    note: kept.length
                        ? `${kept.join(", ")} ${kept.length === 1 ? "is" : "are"} locked and kept.`
                        : "Every marker is back to never gated.",
                    lines: [],
                });
            } else if (kept.length) {
                window.PlexoraToast?.show?.({
                    title: `${kept.join(", ")} ${kept.length === 1 ? "is" : "are"} locked`,
                    note: "The locked gate was kept. Unlock it under the gate to clear it.",
                    lines: [],
                });
            }
        } catch (error) {
            console.error("gating: could not clear the gates", error);
            window.PlexoraToast?.show?.({ title: "Could not clear the gates",
                                          note: String(error?.message || error), lines: [] });
        } finally {
            this.clearing = false;
            if (button) button.disabled = false;
        }
    }

    /**
     * The icon, its tooltip and whether it can be pressed.
     *
     * Guarded on the state it last drew, because this runs on every marker
     * change as well as on every press, and the icon swap is an `innerHTML`
     * write.
     */
    syncAutoButton() {
        const node = document.getElementById("gate_auto_button");
        if (!node) return;
        const fullName = this.gateMarker
            ? this.dataLayer.getFullChannelName(this.gateMarker) : null;
        const state = this.autoBusy ? "busy"
            : (fullName && this.preAutoGates.has(fullName)) ? "revert" : "auto";
        if (node.dataset.state === state) return;
        node.dataset.state = state;
        node.classList.toggle("is-revert", state === "revert");
        node.classList.toggle("is-busy", state === "busy");
        // Not while the fit is in flight: a second click would read the
        // still-unrecorded `preAutoGates` entry and start a second one.
        node.disabled = state === "busy";
        const label = state === "revert" ? "Restore previous threshold" : "Auto threshold";
        node.title = label;
        node.setAttribute("aria-label", label);
        node.innerHTML = state === "revert"
            ? '<span class="fas fa-rotate-left"></span>'
            : '<span class="fas fa-wand-magic-sparkles"></span>';
    }

    async autoGate() {
        if (!this.gateMarker) return;
        // Asked every press rather than once per marker: the fit is made on
        // the cells QC passed, and a region drawn since the last press
        // changes which those are. The server caches the fit per QC state,
        // so an unchanged one costs a lookup.
        const marker = this.gateMarker;
        await this.gatingList.getGatingGMM(marker, [], { auto: true });
        // The marker can change while the fit is in flight (Z/X, the
        // dropdown, an agent). setGateRange writes the marker on screen, so
        // a late fit would land on that one instead of the one asked for.
        if (this.gateMarker !== marker) return;
        const packet = this.gatingList.hasGatingGMM[marker];
        if (!packet || packet.gate === undefined) return;
        const range = this.getGateRange(this.gateMarker);
        const factor = Math.pow(10, this.dataLayer.gateDecimals(range));
        const gate = Math.floor(parseFloat(packet.gate) * factor) / factor;
        const values = [gate, range[1]];
        this.setGateRange(values, CSVGatingList.events.SELECTION_CHANGED, { counted: false });
        this.syncGateSlider();
        this.paintQcNote();
    }

    /** This plugin's cell layer: the name core registered it under. */
    layerName() {
        return this.gatingList?.pluginName || "gating";
    }

    /**
     * "Positive cells: 1,234 / 6,257" -- the whole image, by the gate the
     * layer drew (ImageViewer.updateSegmentationFilter): its `gateCount` when
     * the gate was evaluated here, else the size of the server's id list.
     * Hidden until that gate is this marker's, so a count never belongs to
     * the marker before. Repainted on `plexora:cell-gate-changed`.
     */
    paintGateCount() {
        const node = document.getElementById("gate_count");
        if (!node) return;
        const viewer = this.ctx.viewer;
        const layer = viewer?.getCellLayer?.(this.layerName());
        const fullName = this.gateMarker ? this.dataLayer.getFullChannelName(this.gateMarker) : null;
        const current = Boolean(fullName && layer?.lastGates && fullName in layer.lastGates);
        const positive = !current ? null
            : Number.isFinite(layer.gateCount) && layer.gateMask ? layer.gateCount
                : layer.filterIds instanceof Set ? layer.filterIds.size : null;
        const total = this.cellTotal(viewer?.ids);
        if (positive === null || !total) {
            node.hidden = true;
            node.replaceChildren();
            return;
        }
        const format = (n) => Number(n).toLocaleString();
        const strong = document.createElement("strong");
        strong.textContent = format(positive);
        node.replaceChildren("Positive cells: ", strong, ` / ${format(total)}`);
        node.title = `${(100 * positive / total).toFixed(1)}% of the image's cells`;
        node.hidden = false;
    }

    /** How many distinct cells the table has: one id can have several rows. */
    cellTotal(ids) {
        if (!ids?.length) return 0;
        if (this._cellTotal?.ids === ids) return this._cellTotal.n;
        let max = 0;
        for (let i = 0; i < ids.length; i += 1) if (ids[i] > max) max = ids[i];
        const seen = new Uint8Array(max + 1);
        let n = 0;
        for (let i = 0; i < ids.length; i += 1) {
            if (!seen[ids[i]]) { seen[ids[i]] = 1; n += 1; }
        }
        this._cellTotal = { ids, n };
        return n;
    }

    /**
     * Which cells the Auto fit was made on, when QC has been run: the cells
     * QC failed are left out of it (the gate still applies to every cell).
     * Shown once a fit for this marker has been fetched; hidden otherwise.
     *
     * Not how many cells QC does not call for the marker: the gate on screen
     * is the threshold alone (ImageViewer.evaluateGateLocally), so there is
     * no such count to give.
     */
    paintQcNote() {
        const node = document.getElementById("gate_qc_note");
        if (!node) return;
        const packet = this.gateMarker ? this.gatingList.hasGatingGMM[this.gateMarker] : null;
        const qc = packet && packet.qc_exclusion;
        if (!qc || !qc.applied) {
            node.hidden = true;
            node.textContent = "";
            return;
        }
        const fmt = (n) => Number(n || 0).toLocaleString();
        const kept = Math.max(0, (qc.n_cells || 0) - (qc.n_left_out || 0));
        // Short enough for the sidebar's one line; the whole sentence is
        // the tooltip.
        node.textContent = `QC-passed cells only \u00b7 ${fmt(qc.n_left_out)} left out by QC`;
        node.title = `Auto fitted on ${fmt(kept)} QC-passed cells; ${fmt(qc.n_left_out)} `
            + `cells QC called ${qc.mode === "exclude" ? "exclude" : "exclude or warn"} (or `
            + "flagged unreliable for this marker) were left out of the fit. The threshold "
            + "still applies to every cell.";
        node.dataset.heavy = qc.warning ? "true" : "false";
        node.hidden = false;
    }

    /**
     * The marker's distribution, on the same x axis as the slider under it.
     *
     * ONE VALUE, ONE X. The plotting area starts where the slider's rail
     * starts and ends where it ends -- measured off the rail itself, every
     * draw -- and its domain is the slider's own bounds (getGateRange), not
     * the histogram's extent. The rail is inset half a thumb from each end of
     * the track, which is exactly where a native range input puts the thumb's
     * centre at its two extremes; so a handle at 65% of the track has its line
     * at 65% of the plot, directly below it, at every width. The margins are
     * therefore whatever the number boxes and the thumb leave, not constants.
     *
     * The lines are a second handle on the gate. A transparent grip over the
     * plot finds the nearest line under the pointer and drags it through
     * setGateRange -- the same one state the slider writes -- so the slider,
     * the numbers and the cells follow per tick. See onGripDown.
     */
    drawGateDistribution() {
        const target = document.getElementById("gate_distribution_plot");
        // The plot's own SVG alone, a direct child: the step buttons in its
        // corner are the template's and live across every redraw -- and their
        // icons are SVGs too once FontAwesome has drawn them, so a plain
        // select("svg") would take the first chevron instead.
        d3.select(target).selectAll(":scope > svg").remove();
        this.gateDistributionScale = null;
        this.gateDistributionGeometry = null;
        if (!this.gateMarker) return;
        const fullName = this.dataLayer.getFullChannelName(this.gateMarker);
        const desc = this.sidebar.databaseDescription[fullName];
        const histogram = desc?.histogram || [];
        if (!histogram.length) return;

        const box = target.getBoundingClientRect();
        // Hidden (display:none measures 0): onShow draws it once it is not.
        if (!box.width) return;
        // The SVG sits inside the plot's border, so measure from there.
        const originX = box.left + (target.clientLeft || 0);
        const width = target.clientWidth || box.width;
        const height = 120;
        const rail = this.gateSlider?.nodes?.rail?.getBoundingClientRect?.();
        const aligned = rail && rail.width > 0;
        const margin = {
            top: 12,
            bottom: 24,
            left: aligned ? rail.left - originX : 28,
            right: aligned ? originX + width - rail.right : 10,
        };
        const innerWidth = Math.max(1, width - margin.left - margin.right);
        const innerHeight = height - margin.top - margin.bottom;
        const bounds = this.getGateRange(this.gateMarker);
        const xDomain = bounds[1] > bounds[0] ? bounds : d3.extent(histogram, (d) => d.x);
        const yMax = d3.max(histogram, (d) => d.y);
        const xScale = d3.scaleLinear().domain(xDomain).range([0, innerWidth]);
        const yScale = d3.scaleLinear().domain([0, yMax]).range([innerHeight, 0]);
        const line = d3.line()
            .x((d) => xScale(d.x))
            .y((d) => yScale(d.y))
            .curve(d3.curveMonotoneX);
        const values = this.gatingList.gating_channels[fullName] || this.getGateRange(this.gateMarker);

        const svg = d3.select(target)
            .append("svg")
            .attr("width", width)
            .attr("height", height);
        // A histogram bin outside the slider's bounds has nowhere on the
        // shared axis to be drawn, so it is clipped rather than squeezed in.
        svg.append("defs").append("clipPath")
            .attr("id", "gate_distribution_clip")
            .append("rect")
            .attr("width", innerWidth)
            .attr("height", innerHeight + margin.top)
            .attr("y", -margin.top);
        const g = svg.append("g").attr("transform", `translate(${margin.left},${margin.top})`);
        g.append("path")
            .datum(histogram)
            .attr("class", "sidebar-distribution-line")
            .attr("clip-path", "url(#gate_distribution_clip)")
            .attr("d", line);
        // A z-stack: the cells on the plane on screen, shaded under the line
        // (gatingPlanes.js) -- the stack's line is what the gate cuts.
        this.planes?.drawOverlay(g, { xScale, innerHeight, line: true });
        g.append("g")
            .attr("class", "distribution-axis")
            .attr("transform", `translate(0,${innerHeight})`)
            .call(d3.axisBottom(xScale).ticks(3).tickFormat(d3.format(".2f")));
        g.append("g")
            .attr("class", "gate-threshold-lines")
            .selectAll("line")
            .data(values)
            .enter()
            .append("line")
            .attr("class", "gate-threshold-line")
            .attr("x1", (value) => xScale(value))
            .attr("x2", (value) => xScale(value))
            .attr("y1", 0)
            .attr("y2", innerHeight);
        // Over everything, and a little past both ends so a line standing at
        // the edge of the domain -- the upper gate usually is -- can still be
        // taken hold of from outside it.
        const grip = g.append("rect")
            .attr("class", "gate-distribution-grip")
            .attr("x", -GATE_LINE_GRIP)
            .attr("y", -margin.top)
            .attr("width", innerWidth + 2 * GATE_LINE_GRIP)
            .attr("height", innerHeight + margin.top)
            .node();
        grip.addEventListener("pointerdown", (event) => this.onGripDown(event));
        grip.addEventListener("pointermove", (event) => this.onGripMove(event));
        grip.addEventListener("pointerup", (event) => this.onGripUp(event));
        grip.addEventListener("pointercancel", (event) => this.onGripUp(event));
        grip.addEventListener("pointerleave", () => this.paintGripHover(null));

        this.gateDistributionScale = xScale;
        this.gateDistributionGeometry = { grip, innerWidth, innerHeight, group: g };
    }

    /**
     * Only the plane's shading, redrawn in place: a step through the stack
     * changes which cells are shaded, not the stack's line or the lines a
     * hand may be holding -- rebuilding the SVG under a drag would drop it.
     */
    redrawPlaneOverlay() {
        const geometry = this.gateDistributionGeometry;
        if (!this.gateDistributionScale || !geometry?.group) {
            this.drawGateDistribution();
            return;
        }
        geometry.group.selectAll(".gate-plane-distribution").remove();
        this.planes?.drawOverlay(geometry.group, { xScale: this.gateDistributionScale,
                                                   innerHeight: geometry.innerHeight, line: true });
    }

    /** Pointer x in the plotting area's own coordinates. */
    plotX(event) {
        const box = this.gateDistributionGeometry.grip.getBoundingClientRect();
        return event.clientX - box.left - GATE_LINE_GRIP;
    }

    /**
     * Which of the two lines a pointer at `x` would take hold of: the nearer,
     * if it is within reach. Where they coincide, the one that can still
     * move -- the slider's own rule (PlexoraSlider#updateTop): at the right
     * end that is the lower gate, which would otherwise be pinned under the
     * upper one with nowhere left to go.
     */
    lineAt(x) {
        const xScale = this.gateDistributionScale;
        if (!xScale || !this.gateMarker) return null;
        const distances = this.currentGate().map((value) => Math.abs(xScale(value) - x));
        let which = distances[0] < distances[1] ? 0 : 1;
        if (Math.abs(distances[0] - distances[1]) < 0.5) {
            which = x > this.gateDistributionGeometry.innerWidth / 2 ? 0 : 1;
        }
        return distances[which] <= GATE_LINE_GRIP ? which : null;
    }

    /** The gate on screen, as a fresh pair to edit. */
    currentGate() {
        const fullName = this.dataLayer.getFullChannelName(this.gateMarker);
        return [...(this.gatingList.gating_channels[fullName] || this.getGateRange(this.gateMarker))];
    }

    /** The cursor and the thicker line, on the line the pointer would take. */
    paintGripHover(which) {
        const plot = document.getElementById("gate_distribution_plot");
        const geometry = this.gateDistributionGeometry;
        if (!plot || !geometry) return;
        geometry.grip.classList.toggle("is-near", which !== null);
        plot.querySelectorAll(".gate-threshold-line").forEach((node, index) => {
            node.classList.toggle("is-near", index === which);
        });
    }

    onGripDown(event) {
        if (event.button !== undefined && event.button !== 0) return;
        if (!this.gateDistributionGeometry) return;
        const which = this.lineAt(this.plotX(event));
        if (which === null) return;
        event.preventDefault();
        this.gateDistributionGeometry.grip.setPointerCapture?.(event.pointerId);
        this._plotDrag = { which, moved: false, redraw: false };
        const plot = document.getElementById("gate_distribution_plot");
        plot?.classList.add("is-dragging");
        plot?.querySelectorAll(".gate-threshold-line").forEach((node, index) => {
            node.classList.toggle("is-held", index === which);
        });
    }

    /**
     * A tick of a line drag: the pointer's x as a value on the slider's own
     * step grid -- a line cannot land between two gates the handles could not
     * express either -- written through setGateRange, which moves the slider
     * and the numbers and repaints the cells. One state, three views.
     */
    onGripMove(event) {
        const drag = this._plotDrag;
        if (!drag) {
            this.paintGripHover(this.lineAt(this.plotX(event)));
            return;
        }
        const xScale = this.gateDistributionScale;
        if (!xScale) return;
        const range = this.getGateRange(this.gateMarker);
        const step = Math.pow(10, -this.dataLayer.gateDecimals(range));
        const value = PlexoraSlider.snap(xScale.invert(this.plotX(event)), range[0], range[1], step);
        const gate = this.currentGate();
        // Held on its own side of the other line, as a handle is.
        const next = drag.which === 0 ? Math.min(value, gate[1]) : Math.max(value, gate[0]);
        if (next === gate[drag.which]) return;
        gate[drag.which] = next;
        drag.moved = true;
        this.setGateRange(gate, CSVGatingList.events.GATING_BRUSH_MOVE);
    }

    /** Release: the commit a slider release makes, if anything moved. */
    onGripUp(event) {
        const drag = this._plotDrag;
        if (!drag) return;
        this._plotDrag = null;
        this.gateDistributionGeometry?.grip?.releasePointerCapture?.(event.pointerId);
        const plot = document.getElementById("gate_distribution_plot");
        plot?.classList.remove("is-dragging");
        plot?.querySelectorAll(".gate-threshold-line.is-held")
            .forEach((node) => node.classList.remove("is-held"));
        if (drag.moved) {
            this.setGateRange(this.currentGate(), CSVGatingList.events.SELECTION_CHANGED);
        }
        if (drag.redraw) this.schedulePlotRedraw();
    }

    /** A click on ‹ or ›: which one, from its data attribute. */
    onNudgeClick(event) {
        const button = event.target.closest?.("[data-nudge]");
        if (!button) return;
        // Held explicitly: Safari and WebKit do not focus a button on click,
        // and the arrow keys that follow need somewhere to land.
        button.focus?.({ preventScroll: true });
        this.nudgeLowerGate(Number(button.dataset.nudge));
    }

    /**
     * The arrow keys on a focused ‹ or ›: one step each, the way they move
     * the focused handle -- Left and Down lower, Right and Up raise, and a
     * held key repeats. Either button takes all four; the key says which
     * way, not the button. A modified arrow is somebody else's.
     */
    onNudgeKey(event) {
        if (!event.target.closest?.("[data-nudge]")) return;
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        const direction = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key];
        if (!direction) return;
        // Taken even at the end of the track, where nothing moves: a Down
        // that fell through would scroll the sidebar instead.
        event.preventDefault();
        this.nudgeLowerGate(direction);
    }

    /**
     * The lower threshold one step down or up. PlexoraSlider#nudge is the
     * arrow key's own path -- the slider's step, its constraint, then the
     * tick and the commit that setGateRange already answers -- so the box,
     * the handle, the line and the cells follow, and the save is scheduled,
     * exactly as for Left/Right on the focused handle. No step is worked out
     * here.
     */
    nudgeLowerGate(direction) {
        if (!this.gateMarker || !this.gateSlider) return false;
        return this.gateSlider.nudge("low", direction);
    }

    /** The two buttons follow the slider: off when it is (a constant column). */
    syncNudgeButtons() {
        const off = !this.gateSlider || this.gateSlider.el?.classList.contains("is-disabled");
        document.querySelectorAll("#gate_distribution_plot [data-nudge]")
            .forEach((node) => { node.disabled = Boolean(off); });
    }

    /**
     * What is wrong with the frame this marker's numbers sit in, if anything.
     *
     * The three inputs -- the feature table, the segmentation mask and the
     * image -- come out of three steps of a pipeline, are named by hand, and
     * are attached one at a time. Nothing in any of the files says they belong
     * together, so a table paired with the wrong image, or a mask exported at
     * a different resolution than the image it was segmented from, produces a
     * panel that WORKS: the gate moves, cells light up, and the numbers on
     * screen belong to something else.
     *
     * Asked of core, once, because it is a question about the project and not
     * about gating -- every tool that draws per-cell results over the image
     * has it, and three tools answering it three ways is three answers to
     * disagree about. See models/consistency.py and dataLayer's
     * getConsistencyReport.
     */
    async loadConsistency() {
        this.consistency = await this.dataLayer.getConsistencyReport();
        this.paintConsistency();
    }

    /**
     * The marker-specific half, which core cannot answer: this marker is not
     * an image channel, so moving the gate will change which cells are drawn
     * and nothing at all about the picture underneath them.
     *
     * Only worth saying where the two vocabularies overlap AT ALL. A feature
     * table's columns and an image's channel names are frequently different
     * sets of strings by design -- a panel measured on one instrument and
     * imaged on another -- and on such a project this would fire on every
     * marker, which is not a warning but a description of the project.
     */
    markerFinding() {
        if (!this.gateMarker) return null;
        if (!this.markersShareTheImageVocabulary()) return null;
        if (this.ctx.dataset.image.has(this.dataLayer.getFullChannelName(this.gateMarker))) {
            return null;
        }
        return {
            code: "marker_has_no_channel",
            message: `No image channel is named ${this.gateMarker}, so moving `
                + "this threshold changes which cells are drawn but nothing "
                + "about the image under them.",
        };
    }

    /** Whether any gate-able marker is also a real image channel. Memoized:
     *  both lists are fixed for the life of the panel. */
    markersShareTheImageVocabulary() {
        if (this.markersAreChannels === null) {
            const names = this.getGateMarkerNames();
            if (!names.length) return false;
            this.markersAreChannels = names.some(
                (name) => this.ctx.dataset.image.has(this.dataLayer.getFullChannelName(name)));
        }
        return this.markersAreChannels;
    }

    /**
     * Draw the notes, or take the block away when there are none.
     *
     * Rebuilt rather than diffed: there are at most a handful of these, they
     * change only when the marker changes, and the alternative is a second
     * copy of the same list to keep in step with the first.
     */
    paintConsistency() {
        const target = document.getElementById("gate_consistency");
        if (!target) return;
        const findings = [...(this.consistency || [])];
        const marker = this.markerFinding();
        if (marker) findings.push(marker);
        if (this.consistencyNotice) findings.push(this.consistencyNotice);
        target.innerHTML = "";
        target.hidden = !findings.length;
        for (const finding of findings) {
            // "info" is a note of something done, not something wrong: a
            // correction in force, or what a Fix found. Same line, no amber.
            const info = finding.level === "info";
            const note = document.createElement("p");
            note.className = info ? "gate-consistency-note is-info" : "gate-consistency-note";
            note.dataset.code = finding.code || "";
            const icon = document.createElement("span");
            icon.className = info ? "fas fa-circle-info" : "fas fa-triangle-exclamation";
            // Decorative: the sentence beside it already says everything, and
            // a screen reader announcing "warning" before each of three notes
            // is three interruptions for no added fact.
            icon.setAttribute("aria-hidden", "true");
            const text = document.createElement("span");
            text.className = "gate-consistency-text";
            text.append(document.createTextNode(finding.message || ""));
            note.append(icon, text);
            const action = this.consistencyAction(finding);
            if (action) note.append(action);
            target.append(note);
        }
    }

    /**
     * The button at the end of a note, or null: Fix where core can correct
     * how the table is read (`fix: "table"`), the same Fix disabled with the
     * reason where it cannot here (`fix_blocked` -- a data node too old to
     * apply one), Undo on the note of a correction in force.
     *
     * Every one of them changes how Plexora READS the table and nothing in
     * the file, which the tooltip says before the click and the note after.
     */
    consistencyAction(finding) {
        let label, title, kind = null;
        if (finding.fix === "table") {
            label = "Fix";
            kind = "fix";
            title = "Correct how Plexora reads this table, checked against the mask. "
                + "Your table file is not changed, and Undo puts it back.";
        } else if (finding.fix_blocked) {
            label = "Fix";
            title = finding.fix_blocked;
        } else if (finding.undo) {
            label = "Undo";
            kind = "undo";
            title = "Read the table exactly as its file says again.";
        } else {
            return null;
        }
        const button = document.createElement("button");
        button.type = "button";
        button.className = "gate-consistency-fix";
        button.textContent = label;
        button.title = title;
        if (kind) {
            button.addEventListener("click", () => this.correctTable(kind, button));
        } else {
            button.disabled = true;
        }
        return button;
    }

    /**
     * Fix or undo, then show the result.
     *
     * A change reloads the page rather than the panel. The cell ids and
     * positions the viewer colours the mask by were read once, when the page
     * was drawn -- the mask layer, the cell dots and hover all hold them -- so
     * the corrected values reach every one of them only through a reload, and
     * the viewer's own saved state brings the view back where it was. Nothing
     * applied (the table already lines up, nothing tried fits) is a sentence
     * under the notes instead, and the page stays as it is.
     */
    async correctTable(kind, button) {
        if (this.correctingTable) return;
        this.correctingTable = true;
        for (const other of document.querySelectorAll("#gate_consistency .gate-consistency-fix")) {
            other.disabled = true;
        }
        button.classList.add("is-busy");
        button.textContent = kind === "fix" ? "Checking…" : "Undoing…";
        const reply = kind === "fix"
            ? await this.dataLayer.fixTable()
            : await this.dataLayer.undoTableFix();
        if (reply?.reloaded) {
            button.textContent = "Reloading…";
            window.location.reload();
            return;
        }
        this.correctingTable = false;
        this.consistencyNotice = {
            code: "table_fix_result",
            level: "info",
            message: reply?.error || reply?.message || "Nothing was changed.",
        };
        await this.loadConsistency();
    }

    // Cheap per-tick update during a drag: reposition the existing threshold lines instead of
    // tearing down and rebuilding the whole histogram/axis (which was the source of drag lag).
    updateGateThresholdLines(values) {
        if (!this.gateDistributionScale) {
            this.drawGateDistribution();
            return;
        }
        const xScale = this.gateDistributionScale;
        d3.select("#gate_distribution_plot")
            .selectAll(".gate-threshold-line")
            .data(values)
            .attr("x1", (value) => xScale(value))
            .attr("x2", (value) => xScale(value));
    }

    /** `keep`: the marker to stay on (a re-read while one is on screen), in
     *  place of the one the saved list last had active. */
    applySavedGating(rows, { keep = null } = {}) {
        let activeRow = null;
        rows.forEach((row) => {
            if (!row || !row.channel || row.channel === "Lasso") return;
            this.gatingList.gating_channels[row.channel] = [row.gate_start, row.gate_end];
            if (row.gate_active) {
                activeRow = row;
            }
        });
        const marker = keep && this.getGateMarkerNames().includes(keep) ? keep
            : activeRow
            ? this.dataLayer.getShortChannelName(activeRow.channel)
            : (this.getGateMarkerNames()[1] || this.getGateMarkerNames()[0]);
        // syncSlot:false - applySavedChannels already placed every active channel (including
        // this one, if it was active) in its correct restored slot; letting setGateMarker's
        // normal slot-1 mirroring run here would clobber whatever channel actually belongs there.
        this.setGateMarker(marker, { force: true, syncSlot: false });
    }

    /**
     * `keepalive`: for a page that is leaving (flushSave). Reached before
     * the first await whenever the saved gates were read, so the request
     * starts while the page is still up.
     */
    async persistGatingList({ keepalive = false } = {}) {
        if (this._savedUnread && !(await this.readSavedBeforeSave())) return null;
        let channels = this.gatingList.gating_channels;
        let selections = this.gatingList.selections;
        if (this.agentPreview) {
            // An agent is only SHOWING a candidate on the slider: whatever
            // else is saved, this marker keeps its stored gate.
            const { fullName, stored } = this.agentPreview;
            channels = Object.assign({}, channels);
            selections = Object.assign({}, selections);
            if (stored) {
                channels[fullName] = stored;
                if (fullName in selections) selections[fullName] = stored;
            } else {
                delete channels[fullName];
                delete selections[fullName];
            }
        }
        const uploaded = [...(this._uploaded || [])];
        this._uploaded = null;
        const answer = await this.api.saveGatingList(channels, selections, { keepalive, uploaded });
        // A locked gate is put back by the server whatever was saved over it;
        // say so, and show the gate it kept, rather than leave the slider
        // showing a value that is no longer the stored one.
        const reverted = (answer && answer.reverted) || [];
        if (reverted.length) {
            window.PlexoraToast?.show?.({
                title: `${reverted.join(", ")} ${reverted.length === 1 ? "is" : "are"} locked`,
                note: "The locked gate was kept. Unlock it under the gate to change it.",
                lines: [],
            });
            await this.reloadFromServer();
        }
        return answer;
    }

    /** Fetch where each gate came from, then repaint what shows it. */
    async loadProvenance() {
        const seq = ++this._provenanceSeq;
        const rows = await this.api.getGateProvenance();
        // A newer request is on its way: its answer is the one to show.
        if (seq !== this._provenanceSeq) return;
        this.provenance = rows;
        this.paintProvenance();
        this.gateMarkerSelect?.setOptions?.(this.getGateMarkerNames());
        // For the marker on screen now, whichever it was when this was asked.
        this.syncReview();
    }

    /** One line under the gate: who set it, how sure, and the user's say. */
    paintProvenance() {
        const target = document.getElementById("gate_provenance");
        if (!target) return;
        const fullName = this.gateMarker ? this.dataLayer.getFullChannelName(this.gateMarker) : null;
        const row = fullName ? this.shownProvenance(this.gateMarker) : null;
        target.replaceChildren();
        if (!row || (!row.method && !row.status)) {
            target.hidden = true;
            return;
        }
        const text = document.createElement("span");
        text.className = "gate-provenance-text";
        text.textContent = describeGateProvenance(row);
        text.title = describeGateProvenance(row, { long: true });
        target.appendChild(text);
        // The agent's notes, dismissed: brought back from here. The sparkle is
        // the header's AI button's own (index.html, `plx-ai-spark`).
        const review = this.reviewFor(this.gateMarker);
        if (review && this.isReviewDismissed(review.key)) {
            const link = document.createElement("button");
            link.type = "button";
            link.className = "gate-provenance-action gate-ai-notes-link";
            link.dataset.aiNotes = "";
            link.title = "Show the agent's notes for this gate";
            link.innerHTML = `${GATE_AI_SPARK}<span>AI Notes</span>`;
            target.appendChild(link);
        }
        const actions = row.status === "locked" ? [["unlocked", "Unlock"]]
            : row.status === "approved" ? [["unapproved", "Unapprove"], ["locked", "Lock"]]
            : row.status === "excluded" ? [["included", "Include"]]
            : [["approved", "Approve"], ["locked", "Lock"]];
        actions.forEach(([status, label]) => {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "gate-provenance-action";
            button.dataset.gateStatus = status;
            button.textContent = label;
            target.appendChild(button);
        });
        target.dataset.confidence = row.confidence || "";
        target.hidden = false;
    }

    /**
     * The review record of the gate `name` holds -- the server's `review`
     * (autogate/explain.py) with `key` (marker @ the session that wrote it)
     * and the provenance `row` -- or null for a gate that is not an
     * automatic one. A gate an agent wrote before the record existed has its
     * reason for notes and no channels.
     */
    reviewFor(name) {
        if (!name) return null;
        const fullName = this.dataLayer.getFullChannelName(name);
        const row = this.provenance[fullName] || this.provenance[name];
        if (!row || GATE_USER_METHODS.includes(row.method)) return null;
        const key = `${name}@${row.session_id || ""}`;
        if (row.review && typeof row.review === "object") return { ...row.review, key, row };
        const agent = typeof row.method === "string"
            && (row.method.startsWith("ai_") || ["agent_set", "needs_review"].includes(row.method));
        if (!agent || !row.reason) return null;
        return { version: 0, supporting: [], notes: String(row.reason), uncertainty: [],
                 needs_review: GATE_REVIEW_STATES.includes(row.state), key, row };
    }

    /**
     * The review in step with the marker on screen: its channels on beside
     * it (those the eye and the chips leave on, while the marker itself is
     * on screen), and its notes over the viewer. Nothing while the panel is
     * away, and nothing switched while an agent holds the view.
     */
    syncReview() {
        const marker = this.gateMarker;
        const review = this._shown ? this.reviewFor(marker) : null;
        if (window.PlexoraAgentBridge?.hasLease?.()) {
            this.reviewNotes?.hide();
        } else if (!review) {
            this.reviewChannels?.release();
            this.reviewNotes?.hide();
        } else {
            const on = this.reviewChannelsEnabled();
            if (this.sidebar.slotShowing?.(marker)) this.reviewChannels?.follow(marker, review, { all: on });
            else this.reviewChannels?.release();
            this.reviewNotes?.show(marker, review, { channelsOff: !on });
        }
        this.paintReviewEvidence();
    }

    /** Whether an automatic gate brings its channels on (the evidence row's eye). */
    reviewChannelsEnabled() {
        try {
            const kept = window.localStorage?.getItem(GATE_REVIEW_CHANNELS_KEY);
            if (kept === "on" || kept === "off") return kept === "on";
        } catch (error) {
            // No storage (a private window): this page's choice, below.
        }
        return !this._reviewChannelsOff;
    }

    setReviewChannelsEnabled(on) {
        this._reviewChannelsOff = !on;
        // The eye is every channel at once: a chip's own choice gives way.
        this.reviewChannels?.clearChoices();
        try {
            window.localStorage?.setItem(GATE_REVIEW_CHANNELS_KEY, on ? "on" : "off");
        } catch (error) {
            // Not kept past this page; it still applies now.
        }
        this.syncReview();
    }

    /** Whether the evidence row's channel list is folded (per browser, like the eye). */
    reviewEvidenceFolded() {
        try {
            const kept = window.localStorage?.getItem(GATE_REVIEW_FOLDED_KEY);
            if (kept === "folded" || kept === "open") return kept === "folded";
        } catch (error) {
            // No storage: this page's choice, below.
        }
        return Boolean(this._reviewEvidenceFolded);
    }

    setReviewEvidenceFolded(folded) {
        this._reviewEvidenceFolded = Boolean(folded);
        try {
            window.localStorage?.setItem(GATE_REVIEW_FOLDED_KEY, folded ? "folded" : "open");
        } catch (error) {
            // Not kept past this page; it still applies now.
        }
        this.paintReviewEvidence();
    }

    /**
     * The AI evidence row under the provenance line: the gate's supporting
     * channels counted and listed, each chip in the colour of the slot
     * drawing it, with the eye (channels on or off) and the fold. Hidden with
     * no automatic gate in the panel, shown with one, and muted (still
     * usable) on a gate set by hand beside automatic ones.
     */
    paintReviewEvidence() {
        const section = document.getElementById("gate_ai_evidence");
        if (!section) return;
        const any = this.getGateMarkerNames().some((name) => this.reviewFor(name) !== null);
        section.hidden = !any;
        if (!any) return;
        const review = this.reviewFor(this.gateMarker);
        section.classList.toggle("is-muted", review === null);
        const on = this.reviewChannelsEnabled();
        const eye = document.getElementById("gate_ai_evidence_toggle");
        if (eye && eye.getAttribute("aria-pressed") !== String(on)) {
            eye.setAttribute("aria-pressed", String(on));
            eye.setAttribute("aria-label", on ? "Hide the AI's channels" : "Show the AI's channels");
            eye.title = on ? "Hide the channels the agent used, for every gate until shown again"
                : "Show the channels the agent used beside each gate it set";
            // Font Awesome swaps a span for its svg, so the icon is replaced, not reclassed.
            eye.innerHTML = `<span class="far ${on ? "fa-eye" : "fa-eye-slash"}" aria-hidden="true"></span>`;
        }
        const folded = this.reviewEvidenceFolded();
        section.classList.toggle("is-folded", folded);
        const fold = document.getElementById("gate_ai_evidence_fold");
        if (fold) {
            fold.setAttribute("aria-expanded", String(!folded));
            const words = folded ? "Show the channel list" : "Fold the channel list";
            fold.setAttribute("aria-label", words);
            fold.title = words;
        }
        const entries = (review?.supporting || []).filter((entry) => entry && entry.display !== false);
        const count = document.getElementById("gate_ai_evidence_count");
        if (count) {
            count.hidden = review === null;
            count.textContent = entries.length
                ? `${entries.length} channel${entries.length === 1 ? "" : "s"}` : "no channels";
        }
        const chips = document.getElementById("gate_ai_evidence_chips");
        if (!chips) return;
        const kept = new Set();
        chips.replaceChildren(...entries.map((entry, i) => {
            const key = entry.channel || `${entry.marker}#${i}`;
            kept.add(key);
            return this.reviewEvidenceChip(entry, on, key);
        }));
        this._evidenceChips.forEach((held, key) => {
            if (kept.has(key)) return;
            held.picker?.destroy?.();
            this._evidenceChips.delete(key);
        });
        chips.hidden = folded || !entries.length;
    }

    /**
     * One supporting channel: a square in the colour of the slot drawing it,
     * which opens the channel colour picker, and its name, which switches
     * that channel alone on or off (over the eye, for this marker). Built
     * once per channel and repainted after, so a picker open on it stays.
     */
    reviewEvidenceChip(entry, on, key) {
        const marker = this.gateMarker;
        let held = this._evidenceChips.get(key);
        if (!held) {
            const chip = document.createElement("span");
            chip.className = "gate-ai-evidence-chip";
            const mount = document.createElement("span");
            mount.className = "gate-ai-evidence-swatch";
            const name = document.createElement("button");
            name.type = "button";
            name.className = "gate-ai-evidence-name";
            chip.append(mount, name);
            held = { chip, mount, name, picker: null, entry };
            name.addEventListener("click", () => this.onEvidenceChipToggle(held.entry));
            if (typeof ColorSwatchPicker === "function") {
                held.picker = new ColorSwatchPicker(mount, {
                    value: "#94a3b8",
                    title: "Channel colour",
                    onChange: (hex) => this.onEvidenceChipColor(held.entry, hex),
                });
            }
            this._evidenceChips.set(key, held);
        }
        held.entry = entry;
        const { chip, name, picker } = held;
        name.textContent = entry.marker;
        const notes = [entry.influence].filter(Boolean);
        const shown = this.reviewChannels?.shownAs(entry) || { color: null, why: null };
        const channel = entry.channel ? this.reviewChannels?.slotName(entry.channel) : null;
        const choice = channel?.name ? this.reviewChannels?.choiceFor(marker, channel.name) : undefined;
        const wanted = choice === undefined ? on : choice;
        chip.classList.remove("is-off", "is-missing", "is-on");
        chip.style.setProperty("--chip-color", shown.color || "");
        if (shown.color) {
            chip.classList.add("is-on");
            notes.push("Click the name to switch it off; the square changes its colour");
        } else if (!wanted) {
            chip.classList.add("is-off");
            if (channel?.present) notes.push("Click the name to switch it on");
        } else {
            chip.classList.add("is-missing");
            notes.push(shown.why ? `Not on screen: ${shown.why}` : "Not on screen");
        }
        const switchable = Boolean(channel?.present);
        name.disabled = !switchable;
        name.setAttribute("aria-pressed", String(Boolean(shown.color)));
        name.setAttribute("aria-label", `${entry.marker}: ${shown.color ? "switch off" : "switch on"}`);
        // A colour only for a channel on screen: there is a slot to give it to.
        if (picker) {
            picker.button.disabled = !shown.color;
            if (shown.color && (picker.value || "").toLowerCase() !== shown.color.toLowerCase()) {
                picker.setValue(shown.color);
            }
            picker.button.title = shown.color ? `${entry.marker}'s colour` : "Not on screen";
        }
        chip.title = notes.join("\n");
        return chip;
    }

    /** A chip's name clicked: that channel alone, on or off, for this marker. */
    onEvidenceChipToggle(entry) {
        const channels = this.reviewChannels;
        if (!channels || !entry?.channel || !this.gateMarker) return;
        const { name, present } = channels.slotName(entry.channel);
        if (!present) return;
        const shown = channels.shownAs(entry);
        channels.setChoice(this.gateMarker, name, !shown.color);
        this.syncReview();
    }

    /** A colour picked on a chip's square: the slot drawing it, and the chip, take it. */
    onEvidenceChipColor(entry, hex) {
        const channels = this.reviewChannels;
        if (!channels || !entry?.channel) return;
        const { name, present } = channels.slotName(entry.channel);
        if (!present) return;
        channels.recolor(name, hex);
        // The chips are kept across the repaint, so a picker still open (its
        // custom colour being dragged) stays as it is.
        this.syncReview();
    }

    isReviewDismissed(key) {
        return this._reviewDismissed.has(key);
    }

    /** The notes dismissed (true) or brought back; the link under the gate follows. */
    setReviewDismissed(key, dismissed) {
        if (dismissed) this._reviewDismissed.add(key);
        else this._reviewDismissed.delete(key);
        this.paintProvenance();
    }

    /**
     * A marker's provenance row as the label should read it: a gate moved by
     * hand since an agent or an automatic fit wrote it is the person's
     * ("Set by hand"), whatever the record says -- saving in the viewer writes
     * no record, so an agent's row outlived the person's change (2026-12-22).
     */
    shownProvenance(name) {
        if (!name || !this.provenance) return null;
        const fullName = this.dataLayer.getFullChannelName(name);
        const row = this.provenance[fullName] || this.provenance[name] || null;
        const range = this.gatingList?.gating_channels?.[fullName];
        if (!row || GATE_USER_METHODS.includes(row.method) || !range
            || row.written_low === null || row.written_low === undefined) return row;
        const low = Number(range[0]), was = Number(row.written_low);
        const moved = Number.isFinite(low) && Number.isFinite(was)
            && Math.abs(low - was) > 1e-6 * Math.max(1, Math.abs(was));
        return moved ? { ...row, method: "manual", state: null, confidence: null, tier: null } : row;
    }

    /** The marker on screen's provenance row, or null. */
    provenanceRow(name) {
        if (!name || !this.provenance) return null;
        return this.provenance[this.dataLayer.getFullChannelName(name)] || this.provenance[name] || null;
    }

    /**
     * The More menu's two switches for the marker on screen, both the user's
     * decision about the marker rather than a gate:
     *
     * - Failed stain: the stain did not work, so no cell can be called
     *   positive. The gate goes to the column's maximum (every cell negative,
     *   as automatic gating writes a failed marker) and the record says why,
     *   so a downstream reader can tell missing data from a true negative.
     * - Skip in automatic gating: a channel that is not a marker to gate --
     *   DNA, autofluorescence, a technical channel. Automatic runs leave it.
     *
     * Neither is offered on a locked gate: the lock keeps the gate as it is.
     */
    markerMenuItems() {
        const marker = this.gateMarker;
        if (!marker) return [];
        const row = this.provenanceRow(marker);
        const locked = row?.status === "locked";
        const failed = row?.method === "failed_marker";
        return [{ separator: true }, {
            label: `${marker}: failed stain`,
            checkbox: true,
            checked: failed,
            disabled: locked,
            title: failed ? "Not a failed stain: clear the gate"
                : "No cell can be called positive: gate at the maximum, recorded as a failed stain",
            onSelect: () => this.onFailedStainClick(!failed),
        }, {
            label: `${marker}: skip in automatic gating`,
            checkbox: true,
            checked: row?.status === "excluded",
            disabled: locked || failed,
            title: "For DNA, autofluorescence and technical channels",
            onSelect: () => this.onStatusClick(row?.status === "excluded" ? "included" : "excluded"),
        }];
    }

    async onFailedStainClick(failed) {
        const marker = this.gateMarker;
        if (!marker) return;
        try {
            if (failed) {
                const top = this.getGateRange(marker)[1];
                this.setGateRange([top, top], CSVGatingList.events.SELECTION_CHANGED,
                                  { exact: true, counted: false });
                this.syncGateSlider();
                // Saved now, not on the debounce: the record is of the saved gate.
                window.clearTimeout(this._saveGatingTimer);
                this._saveGatingTimer = null;
                await (this._gatingSaveChain || Promise.resolve());
                await this.persistGatingList();
                await this.api.markFailedStain(marker, true);
            } else {
                await this.api.markFailedStain(marker, false);
                await this.clearGates([marker]);
            }
        } catch (error) {
            window.PlexoraToast?.show?.({ title: "Could not change the failed-stain flag",
                                         note: String(error.message || error), lines: [] });
        }
        await this.loadProvenance();
    }

    async onStatusClick(status) {
        if (!this.gateMarker) return;
        try {
            await this.api.setGateStatus(this.gateMarker, status);
        } catch (error) {
            window.PlexoraToast?.show?.({ title: "Could not change the gate's status",
                                         note: String(error.message || error), lines: [] });
            return;
        }
        await this.loadProvenance();
    }

    /**
     * Take on gates somebody else saved -- an agent, through the viewer
     * control plane (gatingAgentBridge.js; core's services/agentBridge.js).
     *
     * The same two steps a page load takes, in the same order: fetch the
     * saved list through this plugin's own client, then `applySavedGating`,
     * which re-selects the active marker with `force` -- and that re-selection
     * is what a slider move ends in too (ensureGateSelection fires
     * SELECTION_CHANGED), so the overlay redraws against the new gate exactly
     * as it would after a drag.
     *
     * The list replaces what this page holds rather than merging into it: a
     * gate cleared elsewhere has to disappear here, and `gating_channels` is
     * emptied IN PLACE because CSVGatingList holds that object. Nothing is
     * written back -- `_applyingRemote` holds the save that setGateMarker would
     * otherwise schedule, which would be this tab echoing the other writer's
     * gates to the server as its own.
     *
     * Skipped while the sidebar is still restoring: that restore is reading
     * the same list, and applying it twice would race the two.
     *
     * The marker on screen stays on screen. Re-selecting the one the list
     * last had active moved the panel off the marker an agent's look was
     * playing on every gate the session wrote -- the look ended, and another
     * marker's gate came up as if it were being gated again.
     *
     * `read`: rows just read by the caller (readSavedBeforeSave), applied
     * as they are rather than asked for again.
     *
     * @returns whether anything was applied.
     */
    async reloadFromServer(read = null) {
        if (this.sidebar.isRestoring()) return false;
        this.agentPreview = null;
        this.loadProvenance();
        let rows = Array.isArray(read) ? read : await this.api.getSavedGatingList();
        // A gate moved here and not saved yet, or moved while the list was
        // being read, is not in it: saved first, and the list read again.
        while (!read && Array.isArray(rows) && this.savePending()) {
            await this.flushSave();
            rows = await this.api.getSavedGatingList();
        }
        if (!Array.isArray(rows)) return false;
        // The saved list is on the panel now: saves may go ahead.
        this._savedUnread = false;
        const gates = this.gatingList.gating_channels;
        Object.keys(gates).forEach((key) => delete gates[key]);
        this._applyingRemote = true;
        try {
            if (rows.length) {
                this.applySavedGating(rows, { keep: this.gateMarker });
            } else if (this.gateMarker) {
                this.setGateMarker(this.gateMarker, { force: true, syncSlot: false });
            }
            // The marker list's gated-indicator dots read gating_channels.
            this.populateGateSelect();
        } finally {
            this._applyingRemote = false;
        }
        return true;
    }

    /**
     * Load Gates: the rows of a gates CSV (the upload route's answer), made
     * this sample's gates -- the panel's button, a file dropped on the list
     * and a confirmed desktop drop all end here (CSVGatingList#applyGates).
     *
     * Merged into `gating_channels`, not replacing it: a marker the file does
     * not name keeps its gate. A row whose `thresholded` is empty is a marker
     * the file left ungated, so it goes back to THIS sample's full range (the
     * file's numbers are the other sample's). A CSV from an older build has
     * no `thresholded`; its `gate_active` named only the marker on screen
     * when it was written, so its numbers are taken as they are.
     *
     * The marker on screen stays on screen, alone in the drawn gate and on
     * the slider at its loaded value, and the list is saved: the load used
     * to stop at the legacy list's own maps, which drew every gated marker in
     * the file at once and was lost on a reload.
     */
    loadGates(rows) {
        if (!Array.isArray(rows)) return;
        this.agentPreview = null;
        const names = this.getGateMarkerNames();
        rows.forEach((row) => {
            if (!row || !row.channel || row.channel === "Lasso") return;
            const name = this.dataLayer.getShortChannelName(row.channel);
            if (!names.includes(name)) return;
            const fullName = this.dataLayer.getFullChannelName(name);
            const gated = "thresholded" in row ? Boolean(row.thresholded) : true;
            const range = [Number(row.gate_start), Number(row.gate_end)];
            if (gated && !range.every(Number.isFinite)) return;
            this.gatingList.gating_channels[fullName] = gated ? range : this.getGateRange(name);
            (this._uploaded ||= new Set()).add(fullName);
            // Auto's way back is to the gate before the load, not this one.
            this.preAutoGates.delete(fullName);
        });
        if (this.gateMarker) {
            this.setGateMarker(this.gateMarker, { force: true, syncSlot: false });
        }
        // The marker list's gated-indicator dots read gating_channels.
        this.gateMarkerSelect?.setOptions?.(this.getGateMarkerNames());
        this.scheduleSaveGating();
    }

    scheduleSaveGating() {
        if (this.sidebar.isRestoring() || this._applyingRemote) return;
        window.clearTimeout(this._saveGatingTimer);
        this._saveGatingTimer = window.setTimeout(() => {
            // Nothing waiting any more (flushSave reads it).
            this._saveGatingTimer = null;
            // Behind the save before it. A save is the whole list, so of those
            // waiting only the last goes; flushSave takes its place.
            const mine = this._saveQueued = {};
            this._gatingSaveChain = (this._gatingSaveChain || Promise.resolve()).then(() => {
                if (this._saveQueued !== mine) return null;
                this._saveQueued = null;
                return this.persistGatingList();
            });
        }, 400);
    }

    /** Whether a gate was moved here and its save has not been sent. */
    savePending() {
        return (this._saveGatingTimer !== null && this._saveGatingTimer !== undefined) || Boolean(this._saveQueued);
    }

    /** Every save sent so far, answered (`api.written` then knows its revision). */
    savesAnswered() {
        return Promise.resolve(this._gatingSaveChain).catch(() => null);
    }

    /**
     * Send a gate save still waiting on its debounce, or behind a slow save, now, for a page that is
     * leaving (views/datasetNav.js's walk): the timer would die with the
     * page, and a gate moved just before N with it. Straight to the request,
     * not through _gatingSaveChain, which would start it too late to be sent.
     * Not while the saved gates are unread: the list here is the default
     * one, and the read persistGatingList makes first cannot finish now.
     */
    flushSave({ keepalive = false } = {}) {
        if (!this.savePending()) return null;
        window.clearTimeout(this._saveGatingTimer);
        this._saveGatingTimer = null;
        this._saveQueued = null;
        if (this._savedUnread) return null;
        return this.persistGatingList({ keepalive });
    }

    /** Put the slider back in step with the gate, silently: this is the plugin
     *  catching the control up, not the user moving it. */
    updateGateReadout(values) {
        this.gateSlider?.set([...values], { silent: true });
    }

    getGateRange(name) {
        const fullName = this.dataLayer.getFullChannelName(name);
        const desc = this.sidebar.databaseDescription[fullName] || {};
        return [desc.min || 0, desc.max || 1];
    }

    // A marker only counts as "gated" once its stored range differs from its
    // own full data range (getGateRange) -- ensureGateSelection() seeds every
    // marker the user merely browses to in the dropdown with that same full
    // range, so membership in gating_channels alone would over-count markers
    // nobody actually narrowed.
    hasCustomGate(name) {
        const fullName = this.dataLayer.getFullChannelName(name);
        const range = this.gatingList.gating_channels[fullName];
        if (!range) return false;
        const defaultRange = this.getGateRange(name);
        return range[0] !== defaultRange[0] || range[1] !== defaultRange[1];
    }

    // {fullChannelName: [low, high]} for every marker with a real, user-set
    // gate -- independent of gatingList.selections, which only ever holds
    // the single currently-displayed marker (ensureGateSelection() resets it
    // on every marker switch, by design, for the live single-marker slider/
    // segmentation-outline view). Used for exports (e.g. save-to-AnnData)
    // that need *all* gated markers, not just the one on screen right now.
    getCustomGatedChannels() {
        const result = {};
        for (const name of this.gatingList.columns) {
            if (!this.hasCustomGate(name)) continue;
            const fullName = this.dataLayer.getFullChannelName(name);
            result[fullName] = this.gatingList.gating_channels[fullName];
        }
        return result;
    }

    // Hover-tooltip text for the marker dropdown's gated-indicator dot; null
    // means "don't show a dot" (SearchableSelect skips rendering it).
    describeGateIndicator(name) {
        // A marker the Single Cell Classifier decides: its calls, not a range.
        const classified = this.classifier?.describeIndicator(name);
        if (classified) return classified;
        // A gating session's layer beside a threshold that still decides: the
        // dot is drawn hollow (gating.css matches these words), and the gate
        // follows them.
        const layer = this.classifier?.describeSessionLayer?.(name) || null;
        const fullName = this.dataLayer.getFullChannelName(name);
        if (!this.hasCustomGate(name)) {
            // A marker an automatic run gated that has no gate now (put back
            // to its full range since): still marked, saying what it was.
            // Clear removes the record, and with it the dot.
            const was = this.provenance[fullName] || this.provenance[name];
            if (layer || !was || was.written_low === null || was.written_low === undefined) {
                return layer;
            }
            return `No gate now · gated before at ${this.sidebar.formatValue(was.written_low)}`
                + ` · ${describeGateProvenance(was, { long: true })}`;
        }
        const range = this.gatingList.gating_channels[fullName];
        const row = this.shownProvenance(name);
        const how = row ? ` · ${describeGateProvenance(row, { long: true })}` : "";
        const gated = `Gated ${this.sidebar.formatValue(range[0])}–${this.sidebar.formatValue(range[1])}${how}`;
        return layer ? `${layer} · ${gated}` : gated;
    }

    // Gate-specific rounding: precision is derived from the channel's own
    // observed range (dataLayer.gateDecimals) instead of the isTransformed
    // config flag, so it can't silently drift out of sync with the data's
    // actual scale. Floors the low handle / ceils the high handle (at that
    // precision) so rounding never excludes boundary cells.
    //
    // That precision is a FLOOR, per value (dataLayer.gateValueDecimals): a
    // dragged gate is on the grid and comes out as it went in, and a typed
    // 7.42 on a marker whose grid is whole numbers stays 7.42 instead of
    // being floored to 7 behind the user's back.
    normalizeGateRange(values, range) {
        const sorted = [...values].map((value) => parseFloat(value)).sort((a, b) => a - b);
        const factor = (value) => Math.pow(10, this.dataLayer.gateValueDecimals(range, value));
        const [low, high] = [factor(sorted[0]), factor(sorted[1])];
        // The epsilon is not superstition. `0.29 * 100` is 28.999999999999996,
        // so flooring an on-grid value drops it a whole step -- which, now that
        // the slider's step IS this grid, would walk a gate downwards a little
        // every time it was touched.
        return [Math.floor(sorted[0] * low + 1e-9) / low,
                Math.ceil(sorted[1] * high - 1e-9) / high];
    }
}


/**
 * @class GateContrastControl - the gated marker's contrast window, over the
 * viewer: two lines added to core's canvas caption, under the sample's name
 * and the "Toggle selected cells" key, on the same ground.
 *
 * Gating is judged by eye against the image, and the image is only useful at
 * a window that shows the marker: a gate set on a channel levelled for
 * somebody else's question is set against the wrong picture. This puts that
 * window a few centimetres from the cells it is being judged against, so the
 * user does not walk to the Image Channels card and back for every marker.
 *
 * IT HOLDS NO WINDOW OF ITS OWN. The window is the base sidebar's `slot.range`
 * for whichever switched-on slot is drawing the gated marker -- the one the
 * Image Channels card's slider draws too. A drag here goes through
 * `ViewerSidebar#setSlotWindow`, the same path a drag of that slider takes,
 * which moves that slider as well; a drag there fires the BRUSH_MOVE the
 * image repaints on, and this redraws itself from `slot.range` on it. Two
 * views of one number, not two numbers kept in step.
 *
 * Shown while the Thresholding panel is, and only while the gated marker is
 * actually on screen: a window for a channel nobody is looking at would be a
 * slider that changes nothing visible.
 *
 * The user may drag it off the caption, by anything but the slider, to sit
 * beside the cells being judged (core's `ctx.view.movable`; the x beside the
 * name puts it back). Under the pointer it stands on a pane of glass, which
 * is what says it can be picked up. It is the same element wherever it is, so hiding it with the
 * panel, a change of marker or of view leaves it where it was left; and the
 * place is kept for the tab, so the next sample opens with it there.
 */
class GateContrastControl {
    constructor(controller) {
        this.controller = controller;
        this.sidebar = controller.sidebar;
        this.el = null;
        this.nameNode = null;
        this.slider = null;
        this.movable = null;
        //: Whether the panel wants it (between onShow and onHide).
        this.wanted = false;
        //: The slot this is a view of, or null while hidden.
        this.slotIndex = null;
        //: True while this control is the one writing, so the BRUSH_MOVE its
        //: own write raises is not read back into it mid-drag.
        this.driving = false;
        this.disposed = false;
        // No unbind on the event handler: a removed plugin's listeners are
        // stood down by `disposed` instead.
        const events = ChannelList.events;
        controller.eventHandler.bind(events.BRUSH_MOVE, (detail) => {
            if (this.driving || this.slotIndex === null) return;
            if (detail && detail.name === this.controller.gateMarker) this.sync();
        });
        controller.eventHandler.bind(events.CHANNELS_CHANGE, () => this.sync());
    }

    show() {
        this.wanted = true;
        this.sync();
    }

    hide() {
        this.wanted = false;
        this.sync();
    }

    dispose() {
        this.disposed = true;
        this.slotIndex = null;
        this.movable?.dispose();
        this.slider?.destroy();
        this.el?.remove();
        this.el = null;
        this.slider = null;
        this.movable = null;
    }

    /** Built into core's canvas caption the first time it is needed. */
    mount() {
        if (this.el?.isConnected) return true;
        const caption = document.querySelector(".viewer-canvas-caption");
        if (!caption) return false;
        this.movable?.dispose();
        const root = document.createElement("div");
        root.id = "gate_contrast_control";
        // `viewer-caption-line`: moved off the caption, it keeps the
        // caption's ground (viewer.css).
        root.className = "gate-contrast viewer-caption-line";
        // What a Guided Tutorial points at (plugins/gating/tutorials/).
        root.dataset.guide = "gating.contrast";
        root.hidden = true;
        // Two lines on the caption's own ground: the marker, then its window
        // with a number at each end. The name alone on its line, so it can be
        // read in full rather than squeezed beside the track; the line also
        // holds the x that puts it back.
        const head = document.createElement("div");
        head.className = "gate-contrast-head";
        this.nameNode = document.createElement("div");
        this.nameNode.className = "gate-contrast-name";
        head.appendChild(this.nameNode);
        const mount = document.createElement("div");
        mount.className = "gate-contrast-slider";
        root.append(head, mount);
        caption.appendChild(root);
        // Moved by the whole control, not the name's line alone: under the
        // pointer it stands on a pane of glass (gating.css), and the glass is
        // what the hand reaches for. Core leaves a press on the slider to the
        // slider. The x that puts it back goes where it always was, at the
        // end of the name's line -- core adds it to the end of the handle,
        // which here would be a third line of its own.
        this.movable = this.controller.ctx?.view?.movable?.(root, {
            id: "contrast", back: "Move back under the sample's name" }) || null;
        if (this.movable?.reset) head.appendChild(this.movable.reset);
        // The Image Channels window's own options (viewerSidebar's
        // syncChannelSlider): logarithmic, whole numbers, the same domain.
        // Bounds are placeholders until `sync` reads the slot's.
        this.slider = new PlexoraSlider(mount, {
            mode: "range", scale: "log", min: 1, max: 255, step: 1,
            low: 1, high: 255,
            decimals: 0, integer: true,
            format: (value) => String(Math.round(value)),
            ariaLabels: ["Contrast window minimum", "Contrast window maximum"],
            onInput: (values) => this.write(values, false),
            onChange: (values) => this.write(values, true),
        });
        // The low number starts in the marker name's column, not indented
        // inside a field sized for the largest value.
        this.slider.el?.classList.add("is-flush-start");
        this.el = root;
        return true;
    }

    /** Point at the gated marker's slot and redraw from it, or step aside. */
    sync() {
        if (this.disposed) return;
        const marker = this.controller.gateMarker;
        const slot = this.wanted ? this.sidebar.slotShowing?.(marker) : null;
        if (!slot) {
            this.slotIndex = null;
            if (this.el) this.el.hidden = true;
            return;
        }
        if (!this.mount()) return;
        this.slotIndex = slot.index;
        if (this.nameNode.textContent !== slot.name) {
            this.nameNode.textContent = slot.name;
            this.el.title = `${slot.name} contrast (the same window as in Image Channels)`;
        }
        const { min, max } = this.sidebar.contrastBounds(slot.name);
        if (min !== this.slider.min || max !== this.slider.max) {
            this.slider.setBounds({ min, max });
            this.sidebar.sizeRangeFields(this.slider, max);
        }
        this.slider.set([Math.max(slot.range[0], min), Math.max(slot.range[1], min)], { silent: true });
        this.el.hidden = false;
    }

    /** A drag or a typed number here, written into the slot itself. */
    write(values, commit) {
        const slot = this.slotIndex === null ? null : this.sidebar.channelSlots[this.slotIndex];
        if (!slot || !slot.enabled || slot.name !== this.controller.gateMarker) {
            this.sync();
            return;
        }
        this.driving = true;
        try {
            this.sidebar.setSlotWindow(this.slotIndex, values, { commit });
        } finally {
            this.driving = false;
        }
    }
}

/**
 * A gate's provenance in a few words, short enough for one line of a 300px
 * panel: "Auto · high", "Agent-refined · moderate · needs review", "Locked".
 * `long: true` spells it out for a tooltip.
 */
function describeGateProvenance(row, { long = false } = {}) {
    const METHODS = long ? {
        gmm: "Set automatically", ai_accepted: "Checked by an agent",
        ai_refined: "Refined by an agent", ai_conditional: "Fitted by an agent within a partner",
        transfer_aligned: "Carried from the reference image",
        agent_set: "Set by an agent", manual: "Set by hand", imported: "Imported",
        rolled_back: "The agent's gate was undone",
        failed_marker: "Failed stain \u2014 no cell positive, gate at the maximum",
        no_positive_population: "No cell positive \u2014 gate at the maximum",
    } : {
        gmm: "Auto", ai_accepted: "Agent-checked", ai_refined: "Agent-refined",
        ai_conditional: "Agent, conditional",
        transfer_aligned: "Carried over", agent_set: "Set by agent", manual: "Set by hand",
        imported: "Imported", rolled_back: "Agent gate undone",
        failed_marker: "Failed stain", no_positive_population: "No positives",
    };
    const STATUS = { locked: "Locked", approved: "Approved",
                     excluded: long ? "Excluded from automatic gating" : "Excluded" };
    const parts = [];
    if (STATUS[row.status]) parts.push(STATUS[row.status]);
    if (row.method && METHODS[row.method] && row.status !== "locked") parts.push(METHODS[row.method]);
    // A conditional gate is written as the plain gate at its threshold; the
    // condition is what makes it right, so it is said wherever the method is.
    const condition = row.condition && row.condition.within ? row.condition : null;
    if (condition && row.status !== "locked") {
        const outside = Number(condition.n_positive_outside);
        parts.push(long
            ? `positive only within ${condition.within}+`
              + (Number.isFinite(outside) && outside > 0
                  ? ` (the gate alone also calls ${outside} ${condition.within}\u2212 cells)` : "")
            : `within ${condition.within}+`);
    }
    if (row.confidence && ["high", "moderate", "low"].includes(row.confidence)) {
        parts.push(long ? `${row.confidence} confidence` : row.confidence);
    }
    // A state the method already says (a failed stain written by
    // `failed_marker`, an empty gate by `no_positive_population`) is not said
    // twice.
    const SAID_BY = { technically_failed: "failed_marker", no_positive_population: "no_positive_population" };
    if (["manual_review_recommended", "technically_failed", "not_binary",
         "insufficient_information", "no_positive_population"].includes(row.state)
        && SAID_BY[row.state] !== row.method) {
        parts.push({ manual_review_recommended: "needs review",
                     technically_failed: "technically failed", not_binary: "not binary",
                     insufficient_information: "needs information",
                     no_positive_population: "no positives" }[row.state]);
    }
    // Why, in the server's words, where it gave one (the provenance route's
    // `reason`): the long form is a tooltip, which has room for it.
    if (long && row.reason) parts.push(String(row.reason));
    return parts.join(" · ");
}
