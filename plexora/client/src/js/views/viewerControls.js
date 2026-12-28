/**
 * @class ViewerControls - wires the core, module-independent sidebar controls:
 * how cells are drawn, and HD tiles. These render whenever the viewer has
 * channels (see index.html's image_kind != 'rgb' gate) regardless of which tool,
 * if any, is currently open -- so their listeners live here instead of inside a
 * specific tool module (previously csvGatingList.js, which meant they silently
 * did nothing unless Thresholding happened to be the active tool on this page
 * view).
 *
 * **Cells is one choice, not several switches.** None / Centroids / Outlines /
 * Filled, exactly one active. This replaced two independent checkboxes, which
 * could express states the renderer had to arbitrate ("Outlines" and
 * "Centroids" both on) and could not express one that matters (Filled). The
 * boundary it draws is the important part: geometry is core's, so a plugin that
 * colours cells supplies a colour per cell id and gets all three
 * representations, rather than shipping a centroid renderer, an outline
 * renderer and a mask renderer of its own.
 *
 * Nothing is drawn over the image on load. A cell layer costs a manifest fetch,
 * a mask pyramid read and a full repaint, and a user who opened a project to
 * look at the image wanted the image. It is turned on by `enableCellLayer()`
 * when a plugin that colours cells activates, using the layer the project
 * recorded (server/models/project.py's CELL_LAYERS).
 *
 * This used to default Outlines on whenever a mask existed, and fall back to
 * centroids when it did not. That produced the worst version of both: a project
 * whose mask pyramid was still being built in the background reported no
 * segmentation yet, so it silently opened on centroids -- for a slide the user
 * had just supplied a mask for -- and the mask only appeared minutes later, if
 * they thought to toggle it.
 */

//: A mask file that is cell outlines as polygons -- a boundary table or
//: GeoJSON (server/utils/boundary_mask.py) -- rather than a raster of ids.
const POLYGON_MASK = /\.(parquet|geojson|json)$/i;

class ViewerControls {

    //: Every representation the control offers, in the order it shows them.
    static MODES = ["none", "centroids", "outlines", "filled"];

    //: The bare letter that takes the selected cells off the image and puts
    //: them back. Printed on the canvas under the filename, so the two cannot
    //: disagree -- see bindOverlayKey and paintOverlayHint.
    //:
    //: T for toggle. Not O: drawn on a canvas, in a corner, an O is a legend
    //: marker or a panel label before it is a key. The letters already claimed
    //: are ROI's v/p/f/r and Space, magic select's E (ROI and QC panels),
    //: QC's Z/X/F and Figure Builder's C and S.
    static OVERLAY_KEY = "t";

    //: What the hint says, in each of the two states. The second is not a
    //: label for a control so much as an answer to "why is nothing drawn": the
    //: Cells buttons still read Outlines while the cells are hidden, because
    //: hiding them is deliberately not a change of mode.
    static OVERLAY_LABELS = {
        on: "Toggle selected cells",
        off: "Selected cells hidden",
    };

    /**
     * @constructor
     * @param seaDragonViewer - the ImageViewer instance
     * @param config - the configuration file (json)
     * @param eventHandler - the event handler for distributing interface and data updates
     */
    constructor(seaDragonViewer, config, eventHandler) {
        this.seaDragonViewer = seaDragonViewer;
        this.config = config;
        this.eventHandler = eventHandler;
        this.mode = "none";
        this.control = null;
        this.buttons = new Map();
        //: The point-size row, shown only while centroids are the drawing. It
        //: is meaningless for the other three, and a control that is present
        //: but inert reads as broken rather than as not applicable.
        this.pointSizeRow = null;
        //: The overlay opacity row, shown exactly while something is drawn over
        //: the image -- a plugin's layer or the project's own mask, which is
        //: the same wish either way. See bindLayerOpacity.
        this.opacityRow = null;
        this.opacitySlider = null;
        //: The link to this project's edit page, labelled with whatever the
        //: project is missing. Null on a viewer that renders no Cells control.
        this.cta = null;
        //: Whether the mode showing is one the USER picked, rather than where
        //: the control started or where a plugin put it.
        //:
        //: Only the automatic paths read it, and only to decide whether they
        //: may take the drawing over. `centroidsFromFallback` answers the same
        //: question for one specific substitution; this answers it for "none",
        //: which is both the initial state and a real choice, and the two are
        //: otherwise indistinguishable.
        this.userChose = false;
        //: The document-level listener, kept so it can be named again.
        this._onOverlayKey = null;
    }

    /**
     * @function currentFilter - ranges the active layer's plugin wants drawn, or
     * {} when there is no active layer (a plain viewer, or one whose tools are
     * all closed). Core asks the viewer who is active rather than reading a
     * named plugin off window, so this works for any plugin.
     */
    currentFilter() {
        return window.__plexora?.seaDragonViewer?.cellLayer?.getColorCodedRanges?.() || {};
    }

    /**
     * @function activeLayer - the cell layer these controls are editing, or null
     * for a viewer with no plugin layers.
     *
     * "Active" and "visible" are different questions: other layers may well be
     * on screen. This is the one whose mode this control shows and whose opacity
     * the slider moves -- the tool the user selected in the sidebar.
     */
    activeLayer() {
        const viewer = this.seaDragonViewer;
        return viewer?.getCellLayer?.(viewer.cellLayerOwner) || null;
    }

    /** Every registered layer, bottom of the stack first. */
    layers() {
        return this.seaDragonViewer?.cellLayers?.() || [];
    }

    /**
     * @function init - binds the Cells control and the HD checkbox. No-ops on
     * datasources that don't render them at all (e.g. RGB quick-view, where
     * index.html never emits the controls).
     */
    init() {
        const control = document.querySelector('#cell_display_control');
        const hdEl = document.querySelector('#viewer_controls_hd');
        if (!control || !hdEl) return;

        this.control = control;
        this.cta = document.querySelector('#cell_data_cta');
        this.maskMenu = document.querySelector('#cell_mask_menu');
        this.bindMaskMenu();
        control.querySelectorAll('[data-cell-mode]').forEach((button) => {
            this.buttons.set(button.dataset.cellMode, button);
        });

        // config.segmentation is the authoritative signal -- it's set only when
        // a segmentation file was actually registered. imageData[0].src is NOT
        // a reliable proxy: it's the label/"Area" channel only when segmentation
        // exists, otherwise it's just the first real image channel (always has
        // a real src), which used to make this evaluate true even with no
        // segmentation at all.
        //
        // Recorded here rather than acted on: the viewer needs to know there is
        // no mask to fetch, whether or not anything asks to draw one.
        if (!this.hasSegmentation()) {
            this.seaDragonViewer.noLabel = true;
        }

        this.refreshAvailability();

        // Delegated, so the disabled check happens in one place and a button
        // added later needs no wiring of its own.
        control.addEventListener('click', (event) => {
            const button = event.target.closest?.('[data-cell-mode]');
            if (!button || button.disabled || !control.contains(button)) return;
            // A click is a decision, so it outranks whatever the automatic
            // fallback chose -- main.js's adoptSegmentation reads both of these
            // to know whether a mask arriving later may take the drawing over.
            this.seaDragonViewer.centroidsFromFallback = false;
            this.userChose = true;
            this.selectMode(button.dataset.cellMode);
        });

        // Left/right arrows across the group, which is what a radiogroup is
        // expected to do and the only way to reach it without a pointer.
        control.addEventListener('keydown', (event) => {
            const step = event.key === "ArrowRight" || event.key === "ArrowDown" ? 1
                : event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1
                : 0;
            if (!step) return;
            const enabled = ViewerControls.MODES
                .filter((mode) => !this.buttons.get(mode)?.disabled);
            const index = enabled.indexOf(this.mode);
            const next = enabled[(index + step + enabled.length) % enabled.length];
            if (!next) return;
            event.preventDefault();
            this.seaDragonViewer.centroidsFromFallback = false;
            this.userChose = true;
            this.buttons.get(next)?.focus();
            this.selectMode(next);
        });

        // Toggle HD (full-precision 16-bit) tile quality
        hdEl.addEventListener('change', e => {
            window.PlexoraTelemetry?.use("view.hd.toggle");
            this.seaDragonViewer.viewerManagerVMain.setHdMode(e.target.checked);
        });

        this.bindPointSize();
        this.bindLayerOpacity();
        this.bindCta();
        this.bindOverlayKey();
        this.bindVolume();
    }

    /**
     * @function bindVolume - offer what can be drawn in the view on screen.
     *
     * The 3-D view has no label path: there, Outlines and Filled are the
     * mask's cell surfaces (services/maskSurfaces.js), which need a 3-D mask
     * and Surface Studio -- and Centroids are not drawn at all. So the row is
     * re-offered on the way into 3-D and out of it (`plexora:view-requested`
     * fires for every step of a scrub; only the edge is news), and when the
     * licence changes. The mode itself is kept: back on a plane, the cells are
     * drawn as they were.
     */
    bindVolume() {
        this._wasVolume = this.inVolume();
        window.addEventListener("plexora:view-requested", () => {
            const volume = this.inVolume();
            if (volume === this._wasVolume) return;
            this._wasVolume = volume;
            this.refreshAvailability();
            this.paintLayerOpacity();
            this.announce();
        });
        // The licence, or a data node's mask known to be 3-D only after load
        // (main.js `trackLabelPlanes`), changes what 3-D can draw.
        const reoffer = () => {
            this.refreshAvailability();
            this.announce();
        };
        window.addEventListener("plexora:license-changed", reoffer);
        window.addEventListener("plexora:labels-changed", reoffer);
    }

    /** Whether the 3-D view, not the plane, is the picture. */
    inVolume() {
        const viewState = window.__plexora?.viewState;
        return Boolean(viewState?.enabled?.() && viewState.isVolume?.());
    }

    /**
     * @function volumeModes - in 3-D, what can be drawn there; null on a plane.
     *
     * Outlines and Filled draw a 3-D mask's cells as surfaces, which is
     * Surface Studio's (`volume:surfaces`): without it, or with a 2-D mask,
     * they are not offered -- not shown greyed, the rule every Pro control
     * follows (services/proFeature.js) -- and come back on the plane.
     */
    volumeModes() {
        if (!this.inVolume()) return null;
        const surfaces = Boolean(window.__plexora?.viewState?.labelsAre3d?.())
            && Boolean(window.PlexoraPro?.allows?.("volume:surfaces"));
        return { none: true, centroids: false, outlines: surfaces, filled: surfaces };
    }

    /**
     * @function bindOverlayKey - one key that takes the selected cells off the
     * image and puts them back.
     *
     * The commonest thing anybody does with an overlay: look at the tissue
     * under it, then look at it again, several times a minute. Reaching the
     * sidebar, finding None, clicking, then finding the mode again is four
     * actions for a comparison that wants to be instant -- and the four-button
     * radiogroup cannot express it at all once a plugin holds the layer, since
     * None is not offered there.
     *
     * A BARE LETTER, not a chord, and that is the one place this departs from
     * services/keyboardShortcuts.js -- which owns the modified chords that work
     * from anywhere, and which notes that bare letters belong to whatever owns
     * the canvas. This one does: the Cells control is the canvas's, and a key
     * pressed twenty times while comparing has to be one key.
     *
     * The key is printed on the canvas under the filename rather than in a
     * menu (see ImageViewer.initProjectLabel), because the thing it acts on is
     * on the canvas and a shortcut nobody can find is a shortcut nobody uses.
     */
    bindOverlayKey() {
        this._onOverlayKey = (event) => {
            if (event.metaKey || event.ctrlKey || event.altKey) return;
            if (String(event.key || "").toLowerCase() !== ViewerControls.OVERLAY_KEY) return;
            // Same guard as every other bare letter in this app: a project
            // named "Tonsil" must not blink the cells on every T of it.
            const active = document.activeElement;
            if (active && (["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)
                || active.isContentEditable)) return;
            // A dialog owns the window while it is up: <dialog> traps focus but
            // not keystrokes, so the guard above does not catch a key pressed
            // with a button focused.
            if (document.querySelector("dialog[open]")) return;
            event.preventDefault();
            this.toggleOverlay();
        };
        document.addEventListener("keydown", this._onOverlayKey);
    }

    /**
     * @function toggleOverlay - hide the selected cells, or show them again.
     *
     * HIDE AND SHOW, NOT OFF AND ON. This went through the mode buttons and the
     * card's eye first, and both are the wrong verb: they mean "I am done with
     * this", so they unload the mask item, drop every layer's per-tile canvases
     * and abandon the point overlay's work. Hiding was therefore instant and
     * showing cost a pyramid read, a filter round trip and a boundary
     * re-render per tile in view -- a toggle that is free one way and slow the
     * other is a toggle nobody presses twice.
     *
     * One boolean on the viewer now, consulted at blit time, with every pixel
     * kept: both directions are one frame. See ImageViewer.setOverlayMuted.
     *
     * Nothing about the sidebar changes, deliberately. What comes back has to
     * be exactly what was taken away -- which layers were showing, how each one
     * was drawn, and which cells each had selected -- and the way to guarantee
     * that is to change none of it.
     */
    toggleOverlay() {
        if (!this.control) return;
        const viewer = this.seaDragonViewer;
        if (!viewer?.setOverlayMuted) return;
        // Nothing on screen to hide, and nothing hidden to bring back: the key
        // would do nothing anybody could see, and the hint is not offered.
        if (!viewer.overlayMuted && !(this.maskWanted() || this.pointsWanted())) return;
        viewer.setOverlayMuted(!viewer.overlayMuted);
        this.paintOverlayHint();
    }

    /** Whether the cells are drawn but currently hidden by the key above. */
    overlayMuted() {
        return Boolean(this.seaDragonViewer?.overlayMuted);
    }

    /**
     * @function paintOverlayHint - print the key on the canvas, or take it
     * away on a project that has nothing to toggle.
     *
     * Small and muted under the filename: discoverable by anybody who reads the
     * corner of the image once, and quiet enough to stop being read after that.
     * The key itself is a `<kbd>` with an outline, because a bare letter over a
     * micrograph reads as a legend marker before it reads as a keyboard key.
     *
     * The sentence changes when the cells are hidden, and that is the only
     * place in the app that says so: the Cells buttons still read Outlines,
     * because hiding is deliberately not a change of mode, so without this a
     * user who pressed the key and looked away has no way back but to guess.
     *
     * Hidden outright rather than greyed when nothing is drawn -- a key that
     * does nothing is worse than no key at all.
     *
     * WHAT IS DRAWN, NOT WHAT COULD BE. This asks `maskWanted`/`pointsWanted`,
     * exactly the pair `toggleOverlay` consults before it does anything, so the
     * printed key and the key's effect cannot come apart. It used to ask
     * `offeredModes`, which is a fact about the PROJECT -- so a viewer sitting
     * on None, with nothing over the image at all, still carried a caption
     * offering to toggle cells that were not there.
     *
     * Muting is deliberately not a mode change (see ImageViewer.setOverlayMuted),
     * so both predicates stay true while the cells are hidden -- which is what
     * keeps the "Selected cells hidden" caption up, the one place in the app
     * that says where they went.
     */
    paintOverlayHint() {
        const hint = document.querySelector('#viewer_overlay_hint');
        if (!hint) return;
        const anything = this.maskWanted() || this.pointsWanted();
        hint.hidden = !anything;
        if (!anything) return;
        const state = this.overlayMuted() ? "off" : "on";
        // Guarded on what it last drew: this runs on every mode change, every
        // repaint of the row and every press.
        if (hint.dataset.state === state) return;
        hint.dataset.state = state;
        hint.classList.toggle("is-off", state === "off");
        const key = hint.querySelector("kbd");
        if (key) key.textContent = ViewerControls.OVERLAY_KEY.toUpperCase();
        const label = hint.querySelector('[data-role="label"]');
        if (label) label.textContent = ViewerControls.OVERLAY_LABELS[state];
    }

    /**
     * @function bindCta - "Add Seg Mask" / "Add Data" opens the Import Sample
     * dialog, scoped to this sample.
     *
     * The link's href goes to the edit page and stays as the no-JS fallback,
     * but following it rebuilds the entire viewer to answer one question about
     * one file.
     *
     * It used to open the requirements modal with `segmentation` and `table`
     * as two REQUIRED fields, so somebody adding only a table was told "Still
     * needed: Segmentation mask." with Cancel as the only way out -- and its
     * path fields took whatever was typed into them as what it was typed AS,
     * so an image put in the mask box became a mask. The import dialog is the
     * one place a file is read for what it is: one compact row (machine, path,
     * Browse -- a file or a folder), detection, a role menu on every row that
     * could be read another way, and nothing required. The intent only says
     * which slot was pressed; it settles a file whose pixels could be either.
     */
    bindCta() {
        if (!this.cta) return;
        this.cta.addEventListener("click", (event) => {
            const importer = window.PlexoraImportSample;
            // The one global that names this project on every viewer page, and
            // what main.js itself reads. The control is handed a config entry,
            // which is keyed BY the name and does not carry it.
            const datasource = window.flaskVariables?.datasource;
            // No dialog available, or nothing to address it to: let the link
            // be a link. The edit page takes the same files, slower.
            if (!importer?.open || !datasource) return;
            event.preventDefault();
            const wantsMask = !this.hasMask();
            const wantsTable = !this.hasTable();
            if (!wantsMask && !wantsTable) return;
            // A sample from a bucket was paired with its table and the table
            // left there (a cohort's CSVs are too big to copy unasked): it is
            // the pick, read and ready, so one press copies it in.
            const pending = wantsTable && window.PlexoraDatasetNav?.pendingTable?.();
            importer.open({
                sample: datasource,
                paths: pending?.path ? [pending.path] : undefined,
                // Both missing: no intent. What the file is decides, and the
                // card then offers whichever of the two is still missing.
                intent: wantsMask && !wantsTable ? "mask"
                    : wantsTable && !wantsMask ? "table" : "cells",
                // Called only when the layers were taken on in place. A mask
                // reloads the page instead (it shifts every channel index);
                // the dialog says so and does it.
                onAdded: () => {
                    this.refreshAvailability();
                    window.__plexora?.watchSegmentation?.();
                },
            });
        });
    }

    /**
     * @function bindPointSize - the centroid dot size slider.
     *
     * Geometry is core's, so this is core's: every plugin that colours cells
     * gets it, and none of them ships a centroid renderer to put it on. Fires
     * on `input` rather than `change` because it is a redraw of what is already
     * in view -- there is nothing to defer to the end of the drag.
     */
    bindPointSize() {
        const slider = document.querySelector('#cell_point_size');
        this.pointSizeRow = document.querySelector('#cell_point_size_row');
        if (!slider) return;
        // The one slider in the app that had no readout at all: the row said
        // "Point size" and then a naked track, and the only way to learn what
        // 1.4 looked like was to find it again by dragging.
        this.pointSizeSlider = new PlexoraSlider(slider, {
            value: this.seaDragonViewer.centroidPointScale ?? 1,
            decimals: 1, ariaLabel: "Point size",
            onInput: (value) => this.seaDragonViewer.setCentroidPointScale?.(value),
        });
        this.paintPointSize();
    }

    /** Show the size slider exactly when there are points to size. */
    paintPointSize() {
        if (this.pointSizeRow) this.pointSizeRow.hidden = this.mode !== "centroids";
    }

    /**
     * @function bindLayerOpacity - how strongly what is drawn over the image
     * sits over it.
     *
     * CANVAS-LEVEL, not a plugin's, and not only a plugin's. Compositing
     * belongs to the viewer the way the mode buttons do, so every plugin that
     * colours cells gets this without shipping a slider -- and so does a
     * project with no tool open at all, which can still turn a segmentation
     * mask on from this same section and has exactly the same reason to want
     * the tissue visible underneath it. It lived in Cell Explorer's panel once,
     * where a second such plugin had to grow a duplicate; it then lived here
     * but only appeared while a plugin held a layer, which left the commonest
     * case -- a mask and no tool -- with no control at all.
     *
     * Whichever layer is active takes it, and core's own layer takes it when no
     * plugin holds one (see ImageViewer.setCellDisplayOpacity).
     *
     * Two events, two costs. `input` fires per pixel of drag and only changes
     * the alpha the tile canvases composite at, which is a redraw. `change`
     * fires once on release, and is the only one a plugin needs to hear in order
     * to persist the value.
     */
    bindLayerOpacity() {
        const slider = document.querySelector('#cell_layer_opacity');
        this.opacityRow = document.querySelector('#cell_layer_opacity_row');
        if (!slider) return;
        this.opacitySlider = new PlexoraSlider(slider, {
            unit: "%", decimals: 0, fieldId: "cell_layer_opacity_value",
            ariaLabel: "Overlay opacity",
            onInput: (value) => {
                const layer = this.activeLayer();
                if (layer) this.seaDragonViewer.setLayerOpacity(layer.name, value / 100);
                else this.seaDragonViewer.setCellDisplayOpacity?.(value / 100);
            },
            onChange: (value) => {
                const layer = this.activeLayer();
                // Only a plugin's layer is announced: the event exists so the
                // tool that owns the layer can persist where the user put it,
                // and core's own layer has no project state to persist into.
                if (!layer) return;
                window.dispatchEvent(new CustomEvent("plexora:cell-layer-opacity-changed", {
                    detail: { layer: layer.name, value: value / 100 },
                }));
            },
        });
        this.paintLayerOpacity();
    }

    /** What the slider is moving right now: the active plugin layer's opacity,
     *  or core's own when no plugin holds one. */
    overlayOpacity() {
        const layer = this.activeLayer();
        if (layer) return layer.opacity;
        const core = this.seaDragonViewer?.cellDisplayOpacity;
        return Number.isFinite(core) ? core : 1;
    }

    /**
     * Put the slider where the drawing actually is, and show it exactly while
     * there is something drawn for it to act on.
     *
     * Keyed on what is ON SCREEN rather than on whether a plugin registered a
     * layer, which is the whole of the change: turning the mask on from this
     * section brings the control with it, tool or no tool.
     */
    paintLayerOpacity() {
        // Not in 3-D: what it fades is drawn on the plane, and the 3-D view's
        // cell surfaces have their own opacity on their card.
        const drawn = (this.maskWanted() || this.pointsWanted()) && !this.inVolume();
        if (this.opacityRow) this.opacityRow.hidden = !drawn;
        if (!this.opacitySlider || !drawn) return;
        // Silent: this is the panel catching up with a layer that changed under
        // it. Announcing it would tell every plugin listening to persist a
        // number none of them was asked for.
        this.opacitySlider.set(Math.round(this.overlayOpacity() * 100), { silent: true });
    }

    /**
     * @function selectMode - draw cells the given way.
     *
     * The one path that changes what the cell layer shows. Both halves of the
     * old pair of handlers live here because they are not independent: turning
     * outlines on means turning centroids off, and the two checkboxes could
     * only express that by each undoing the other after the fact.
     *
     * @param mode - "none" | "centroids" | "outlines" | "filled"
     */
    async selectMode(mode) {
        const next = ViewerControls.MODES.includes(mode) ? mode : "none";
        const button = this.buttons.get(next);
        if (button?.disabled) return;
        // Saying how the cells should be drawn is also saying you want to see
        // them. Before the early return below, so that clicking the mode that
        // is already selected is the way back from a hidden overlay -- which is
        // what somebody who has forgotten about the key will reach for.
        if (next !== "none") {
            if (this.seaDragonViewer?.setOverlayMuted?.(false)) this.paintOverlayHint();
        }
        if (next === this.mode) return;

        const previous = this.mode;
        this.paint(next);
        // Told before the work below, so the label tiles that ensureSegmentationReady
        // renders on their way in are already rendered the right way -- otherwise
        // switching to Filled would draw outlines once and re-render them.
        this.applyMode(next);

        // Not "what did the user just pick" but "what is on screen now": the
        // mask item and the point overlay are one each, shared by every layer,
        // so a second layer drawing outlines has to keep them on when the active
        // layer moves to centroids.
        const wantsMask = this.maskWanted();
        const wantsPoints = this.pointsWanted();

        try {
            this.seaDragonViewer.viewerManagerVMain.sel_outlines = wantsMask;
            await this.seaDragonViewer.updateCentroidVisibility(wantsPoints);
            if (wantsMask) {
                await this.seaDragonViewer.ensureSegmentationReady(true);
                await this.seaDragonViewer.updateSegmentationFilter(this.currentFilter(), true);
            }
            if (wantsPoints) {
                this.seaDragonViewer.setLoading(true);
                try {
                    this.seaDragonViewer.updateCentroidFilter(this.currentFilter(), true);
                } finally {
                    this.seaDragonViewer.setLoading(false);
                }
            }
            if (!wantsMask) {
                this.seaDragonViewer.viewer.forceRedraw();
            }
        } catch (error) {
            console.warn(`Unable to draw cells as "${next}".`, error);
            // Centroids are the fallback only when there are positions to draw:
            // a project with no table, or one whose coordinate roles nobody has
            // answered, would spend the fetch on a manifest with no points in it.
            if (wantsMask && this.canDrawCentroids()) {
                this.seaDragonViewer.viewerManagerVMain.sel_outlines = false;
                await this.seaDragonViewer.updateCentroidFallback(true);
            } else {
                this.paint(previous === next ? "none" : previous);
                this.applyMode(this.mode);
            }
        }

        this.eventHandler.trigger("SELECTION_CHANGED", this.currentFilter());
        this.announce();
    }

    /**
     * Push a mode onto whatever this control is editing: the active layer, or
     * core itself when there is none.
     *
     * Choosing a mode for a layer the user had switched off is also a request to
     * see it -- otherwise the click would visibly do nothing.
     */
    applyMode(mode) {
        const layer = this.activeLayer();
        if (!layer) {
            this.seaDragonViewer.setCellDisplayMode(mode);
        } else {
            if (mode !== "none") {
                this.seaDragonViewer.setCellLayerVisible(layer.name, true);
            }
            this.seaDragonViewer.setCellLayerMode(layer.name, mode);
        }
        // AFTER the write, not with `paint()` before it. What the opacity row
        // keys on is whether anything is drawn, and with a layer active that is
        // a fact about the LAYER's mode -- which is set on the line above. Run
        // from `paint()` alone, the row was reading the mode the layer had a
        // moment ago and stayed hidden through the click that turned it on.
        this.paintLayerOpacity();
        // The overlay hint asks the same question, so it needs the same moment.
        // `paint()` runs it too, which is right when core holds the mode (that
        // one line IS the write); with a layer it was reading yesterday's mode.
        this.paintOverlayHint();
    }

    /** Whether anything on screen is drawn from the label tiles right now. */
    maskWanted() {
        const layers = this.layers();
        if (!layers.length) return this.mode === "outlines" || this.mode === "filled";
        return layers.some((layer) => layer.visible
            && (layer.mode === "outlines" || layer.mode === "filled"));
    }

    /** Whether anything on screen is drawn as points right now. */
    pointsWanted() {
        const layers = this.layers();
        if (!layers.length) return this.mode === "centroids";
        return layers.some((layer) => layer.visible && layer.mode === "centroids");
    }

    /**
     * @function refreshLayerSurfaces - bring the shared surfaces into line with
     * whatever the layers now want.
     *
     * The label item and the point overlay are one each and every layer draws
     * onto them, so neither can be switched by the layer that happened to
     * change. Called after a card's eye is toggled or a tool is removed --
     * selectMode does this work inline for the click that caused it.
     *
     * Without this, turning a layer back on while nothing else was drawing a
     * mask left the mask item unloaded: the layer was visible, its canvases were
     * built, and the eye did nothing anyone could see.
     */
    async refreshLayerSurfaces() {
        const manager = this.seaDragonViewer?.viewerManagerVMain;
        if (!this.control || !manager) return;
        const wantsMask = this.maskWanted();
        const wantsPoints = this.pointsWanted();
        // Loading the mask is the expensive half, so it is done only on the edge
        // -- turning it off and on again for a layer that was already drawing
        // one would re-read the pyramid for nothing.
        const maskArriving = wantsMask && !manager.sel_outlines;
        manager.sel_outlines = wantsMask;
        try {
            await this.seaDragonViewer.updateCentroidVisibility(wantsPoints);
            if (maskArriving) {
                await this.seaDragonViewer.ensureSegmentationReady(true);
                await this.seaDragonViewer.updateSegmentationFilter(this.currentFilter(), true);
            }
            if (wantsPoints) {
                this.seaDragonViewer.updateCentroidFilter(this.currentFilter(), true);
            }
        } catch (error) {
            console.warn("Unable to update what the cell layers draw.", error);
        }
        this.seaDragonViewer.viewer?.forceRedraw?.();
        // An eye that took the last drawing off the canvas takes the opacity
        // control with it, and one that put it back brings it back.
        this.paintLayerOpacity();
        this.paintOverlayHint();
        this.announce();
    }

    /**
     * @function syncToActiveLayer - point the shared controls at whichever layer
     * is now active.
     *
     * Called when a plugin registers, when the user selects a different tool's
     * card, and when one is removed. Purely a repaint: nothing about what is
     * drawn changes here, only what the control says and offers.
     */
    syncToActiveLayer() {
        if (!this.control) return;
        const layer = this.activeLayer();
        this.refreshAvailability();
        this.paint(layer && ViewerControls.MODES.includes(layer.mode)
            ? layer.mode : this.mode);
        this.announce();
    }

    /**
     * @function adoptMode - reflect a mode the viewer switched to on its own.
     *
     * For the automatic paths -- a mask that failed to load, a pyramid that
     * arrived late -- where the drawing has already changed and the control has
     * to agree with it. Deliberately does none of the loading work: the caller
     * has done it, and re-entering selectMode from inside one of those paths
     * would recurse.
     */
    adoptMode(mode) {
        if (!ViewerControls.MODES.includes(mode) || mode === this.mode) return;
        this.paint(mode);
        this.applyMode(mode);
        this.announce();
    }

    /** Move the selection. Visual only -- see selectMode for the work. */
    paint(mode) {
        this.mode = mode;
        this.buttons.forEach((button, name) => {
            const active = name === mode;
            button.classList.toggle("is-active", active);
            button.setAttribute("aria-checked", active ? "true" : "false");
        });
        this.paintPointSize();
        this.paintLayerOpacity();
        this.paintOverlayHint();
    }

    /**
     * Tell the rest of the page. The two legacy events are still fired because
     * they are the cross-file, non-module notification other views already
     * listen for (navbarControls.js, and any plugin that hooked them); the mode
     * event is what a listener that understands all four should use.
     *
     * `layer` is the important addition: with several plugins loaded, a mode
     * change belongs to ONE of them, and a plugin storing the user's choice must
     * ignore the others' -- otherwise opening a second tool and clicking
     * Outlines silently rewrites the first tool's saved preference.
     */
    announce() {
        const layer = this.activeLayer();
        const detail = {
            mode: this.mode,
            available: this.availability(),
            offered: this.offeredModes(),
            // What is on screen, which is narrower than either of the above: a
            // mode can be unavailable and still shown (with the reason on it),
            // or available and hidden (the open tool has no use for it).
            shown: this.shownModes(),
            layer: layer?.name || null,
            opacity: layer ? layer.opacity : null,
            // Which picture the row is for: in 3-D, Outlines and Filled are
            // cell surfaces (services/maskSurfaces.js follows this event).
            volume: this.inVolume(),
        };
        window.dispatchEvent(new CustomEvent("plexora:cell-mode-changed", { detail }));
        window.dispatchEvent(new CustomEvent("plexora:outlines-changed", {
            detail: { enabled: this.maskWanted() },
        }));
        window.dispatchEvent(new CustomEvent("plexora:centroids-changed", {
            detail: { enabled: this.pointsWanted() },
        }));
    }

    /**
     * @function hasSegmentation - whether a mask pyramid exists and can be
     * drawn right now. False while the background conversion job is still
     * running, which is a state the viewer sees often: import starts the job
     * and opens the project without waiting for it.
     */
    hasSegmentation() {
        return Boolean(this.config?.segmentation);
    }

    /**
     * @function maskPending - whether a mask exists but is still being
     * converted. The other half of hasSegmentation: between them, "no mask" and
     * "not yet" are two different projects and want two different answers.
     */
    maskPending() {
        return this.config?.segmentation_status === "pending";
    }

    /**
     * @function hasMask - whether a mask was ATTACHED, converted or not.
     *
     * Deliberately not hasSegmentation(): that answers "can I draw one right
     * now", which is false for the whole length of a background conversion.
     * This answers "is one missing from this project", and the two differ for
     * exactly the project that must never be told to go and add a mask -- the
     * one whose mask is being built as it is asked.
     */
    hasMask() {
        return this.hasSegmentation() || this.maskPending();
    }

    /**
     * @function hasTable - whether this project has per-cell data at all.
     *
     * No dataset block IS the image-only state (see datasetContext.js), so
     * there is no separate flag that could disagree with it. Coarser than
     * canDrawCentroids on purpose: a table whose x/y columns nobody has
     * identified is data that is PRESENT and not yet usable, which is a
     * different problem with a different fix.
     */
    hasTable() {
        return Boolean(this.config?.dataset);
    }

    canDrawOutlines() {
        return this.hasSegmentation() && !this.seaDragonViewer.noLabel;
    }

    /**
     * Filled needs the labels stored whole. A pyramid written already reduced
     * to boundaries (`segmentationMode` "outlines") has no interior pixels, so
     * there is literally nothing to fill -- offering it would be a button that
     * changes nothing.
     */
    canDrawFilled() {
        return this.canDrawOutlines() && this.config?.segmentationMode === "filled";
    }

    canDrawCentroids() {
        return PlexoraDataset.hasCentroids(this.config) && !this.cellsPending();
    }

    /**
     * Whether the project's cells are still being read behind the viewer
     * (views/loadProgress.js sets it while the status carries `table`). The
     * table IS there -- it is a resource the project has, about to work -- so
     * Centroids stays on the row, disabled, saying so.
     */
    cellsPending() {
        return Boolean(window.__plexora?.cellsPending);
    }

    availability() {
        return {
            none: true,
            centroids: this.canDrawCentroids(),
            outlines: this.canDrawOutlines(),
            filled: this.canDrawFilled(),
        };
    }

    /**
     * @function offeredModes - what the control actually shows right now.
     *
     * Two filters, in order. The PROJECT decides what can be drawn at all
     * (availability). An active layer then narrows that to what its plugin can
     * draw -- a tool that only marks a handful of cells has no use for Filled,
     * and offering it is offering a button whose result the tool did not design
     * for. A plugin that declares nothing gets everything the project can do.
     *
     * "None" is offered only while there is NO active layer. With one, the
     * card's own eye toggle is what turns a layer off, and a second control
     * meaning almost-but-not-quite the same thing is the kind of ambiguity that
     * makes both of them feel broken -- unless the layer's plugin lists "none"
     * in its `supportedCellModes`: a tool whose cells are an extra, drawn only
     * when asked, keeps the way back to drawing none of them on the row.
     */
    offeredModes() {
        const available = this.availability();
        const layer = this.activeLayer();
        const supported = layer?.supportedModes || null;
        const offered = {};
        ViewerControls.MODES.forEach((mode) => {
            offered[mode] = Boolean(available[mode])
                && (!supported || supported.includes(mode));
        });
        if (layer && !(supported && supported.includes("none"))) offered.none = false;
        const volume = this.volumeModes();
        if (volume) ViewerControls.MODES.forEach((mode) => { if (!volume[mode]) offered[mode] = false; });
        return offered;
    }

    /**
     * @function unusableReason - why this mode is worth showing even though it
     * cannot be clicked, or null when it is not.
     *
     * The line this draws is between a resource the project HAS that cannot do
     * this yet, and a resource it does not have at all.
     *
     * The first is a fact about the dataset and nothing else: a mask stored as
     * boundaries has no interior to fill, a table nobody has pointed at its
     * coordinate columns has no positions to plot. Neither is fixed by adding
     * anything, so the button stays, disabled, wearing the explanation.
     *
     * The second used to be treated the same way, and should not have been. A
     * greyed "Outlines" reading "Needs a segmentation mask" is a control
     * describing a file the user could supply in about four clicks, with no
     * hint that they can, and it took a quarter of the row to say it. Those
     * modes are hidden now and `ctaLabel()` names what to add instead.
     */
    unusableReason(mode) {
        if (mode === "centroids") {
            if (this.hasTable() && this.cellsPending()) {
                return "The cell table is still being prepared";
            }
            return this.hasTable() && !this.canDrawCentroids()
                ? "This project's table has no cell coordinates yet" : null;
        }
        if (mode === "outlines" || mode === "filled") {
            // Said for both, because both are about to become available and
            // neither is missing anything the user could go and supply.
            if (this.maskPending()) return "The segmentation mask is still being prepared";
            if (mode === "filled" && this.canDrawOutlines() && !this.canDrawFilled()) {
                return "This mask is stored as outlines, so there is nothing to fill";
            }
        }
        return null;
    }

    /**
     * @function shownModes - what the control puts on screen at all, usable or
     * not. The sidebar buttons and the View menu both render from this, so the
     * two cannot come to different conclusions about the same project.
     *
     * Three ways a mode leaves the row, and only the middle one is new:
     *   - the active PLUGIN does not use it -- hidden, no explanation worth a
     *     tooltip (a tool that marks a handful of cells has no use for Filled);
     *   - the PROJECT is missing the resource outright -- hidden, and the link
     *     beside the control names what to add;
     *   - the resource is there but cannot do this -- shown, disabled, with the
     *     reason on it.
     *
     * In 3-D the view decides first (volumeModes): what it cannot draw is
     * not on the row, reason or not.
     *
     * And one collapse: with nothing left but None, there is no choice being
     * offered. None is not an option so much as the state the viewer is already
     * in, and a lone greyed-looking button reads as a broken control rather
     * than as an image-only project. The whole row gives way to the link.
     */
    shownModes() {
        const offered = this.offeredModes();
        const supported = this.activeLayer()?.supportedModes || null;
        const volume = this.volumeModes();
        const shown = {};
        ViewerControls.MODES.forEach((mode) => {
            const usedByTool = !supported || supported.includes(mode);
            // In 3-D a mode the view cannot draw is not on the row at all.
            const drawable = !volume || volume[mode];
            shown[mode] = Boolean(offered[mode])
                || (usedByTool && drawable && Boolean(this.unusableReason(mode)));
        });
        if (!ViewerControls.MODES.some((mode) => mode !== "none" && shown[mode])) {
            ViewerControls.MODES.forEach((mode) => { shown[mode] = false; });
        }
        return shown;
    }

    /**
     * @function ctaLabel - what this project is missing, worded as the thing to
     * go and add, or null when it is missing neither.
     *
     * Only ever names something the edit page can actually take: a mask that is
     * still converting is not missing, and a table whose coordinate roles are
     * unanswered is not missing either -- offering "Add Data" for either would
     * send the user to re-supply a file they already gave.
     */
    ctaLabel() {
        const wantsMask = !this.hasMask();
        const wantsData = !this.hasTable();
        if (wantsMask && wantsData) return "Add Seg Mask / Data";
        if (wantsMask) return "Add Seg Mask";
        if (wantsData) return "Add Data";
        return null;
    }

    /**
     * @function paintCta - show the link, labelled with what is missing.
     *
     * @param sole - whether it is standing in for the mode buttons rather than
     *   sitting beside them, which is the difference between a link that takes
     *   the row and one that takes the end of it.
     */
    paintCta(sole) {
        if (!this.cta) return;
        const label = this.ctaLabel();
        this.cta.hidden = !label;
        if (label) this.cta.textContent = label;
        this.cta.classList.toggle("is-sole", Boolean(label) && sole);
    }

    /**
     * @function refreshAvailability - show and enable what can be drawn now.
     *
     * Called at init, whenever a background mask conversion lands (main.js's
     * adoptSegmentation), and whenever the active layer changes. Every option
     * ships hidden and disabled from the template, so a Filled button is never
     * briefly clickable on a project that cannot fill, and a project with no
     * mask never shows a row of four that becomes a row of two.
     *
     * Disabled and hidden mean different things -- see shownModes for which is
     * which. The buttons stay in the DOM either way: they belong to the
     * control, not to whichever tool happens to be open, and a mask finishing
     * conversion has to be able to bring two of them back.
     */
    refreshAvailability() {
        if (!this.control) return;
        const offered = this.offeredModes();
        const shown = this.shownModes();
        this.buttons.forEach((button, name) => {
            const usable = Boolean(offered[name]);
            button.style.display = shown[name] ? "" : "none";
            button.disabled = !usable;
            const reason = usable ? null : this.unusableReason(name);
            if (reason) button.title = reason;
            else button.removeAttribute("title");
        });
        // Nothing left to choose between: the row gives way to the link, which
        // is the only thing on it that can change the answer.
        const anything = ViewerControls.MODES.some((mode) => shown[mode]);
        this.control.hidden = !anything;
        this.paintCta(!anything);
        this.paintOverlayHint();
        if (this.maskMenu) this.maskMenu.hidden = !this.hasMask();
    }

    /**
     * @function bindMaskMenu - the mask's `⋮`: replace it, or read the file as
     * an image layer instead.
     *
     * The second is the after-import half of the import dialog's role menu.
     * Detection reads pixels and can still be wrong, and the only way back
     * used to be removing the mask from the edit page and adding the file
     * again -- which re-ran the same detection. `/import/reclassify` detaches
     * it and adds it back as an image layer in one step, then the page reloads
     * (the mask's "Area" placeholder leaves the channel list).
     */
    bindMaskMenu() {
        const button = this.maskMenu;
        if (!button) return;
        const datasource = () => window.flaskVariables?.datasource;
        button.addEventListener("click", (event) => {
            event.stopPropagation();
            const menu = window.PlexoraMenu;
            if (!menu || !datasource()) return;
            // Cell outlines stated as polygons have no pixels to draw: the
            // server refuses them too (import_sample.reclassify).
            const outlines = POLYGON_MASK.test(String(this.config?.segmentationSource || ""));
            menu.open(button, [
                {
                    label: "Replace segmentation mask…",
                    title: "Choose another mask file or folder for this sample",
                    onSelect: () => window.PlexoraImportSample?.open({
                        sample: datasource(), intent: "mask",
                        onAdded: () => this.refreshAvailability(),
                    }),
                },
                {
                    label: "Use as an image layer",
                    title: outlines
                        ? "These are cell outlines (polygons), not an image"
                        : "The file was detected as a mask but is an image",
                    disabled: outlines || this.maskPending(),
                    onSelect: () => this.reclassifyMask(datasource()),
                },
            ]);
        });
    }

    async reclassifyMask(datasource) {
        const sure = await window.PlexoraConfirm?.ask?.({
            title: "Use the mask as an image layer?",
            body: "The file stops being this sample's segmentation and is drawn "
                + "as an image layer instead. Outlines and anything drawn from "
                + "the mask go with it. Nothing is deleted, and the file can be "
                + "made the mask again from its layer's menu.",
            confirm: "Use as image layer",
        });
        if (sure === false) return;
        const task = window.PlexoraStatus?.begin?.("Changing the mask");
        try {
            const response = await fetch(plexoraUrl("import/reclassify"), {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({sample: datasource, layer: "__mask__", as: "image"}),
            });
            const result = await response.json();
            if (!response.ok) throw new Error(result.error || "Could not change it.");
            task?.done?.();
            window.location.reload();
        } catch (error) {
            task?.fail?.(error.message || "Could not change it.");
        }
    }

    /**
     * @function enableCellLayer - turn on the layer this project draws cells
     * with, for a plugin that colours them.
     *
     * Two separate questions, deliberately kept apart:
     *
     * WHICH LAYER -- mask or points -- is the project's, recorded on it
     * (server/models/project.py's CELL_LAYERS). A plugin does not get to
     * overrule that, or the answer would change depending on which tool was
     * opened first.
     *
     * HOW TO DRAW THE MASK -- filled or outlines -- is the plugin's, because it
     * depends on what the plugin is showing. A tool that colours every cell by
     * a phenotype wants filled; one that marks a few cells wants outlines over
     * visible tissue.
     *
     * @param preference - "filled" | "outlines" | "centroids" | null, from the
     *   plugin's `preferredCellMode`. "segmentation" is accepted as an older
     *   spelling of "outlines". Anything the project or the mask cannot
     *   actually do falls back rather than failing.
     *
     * The recorded layer is a preference, not a promise: a mask whose pyramid
     * is still being built cannot be drawn yet, so this falls back to centroids
     * for now and leaves the stored choice alone. main.js polls the conversion
     * job and swaps the drawing over when it lands.
     *
     * @param name - the layer this is being decided for, or null for core's own
     *   control on a viewer with no layers.
     *
     * Does nothing if that layer is already drawing something -- the user's own
     * choice outranks a tool's opinion, and re-opening a tool must not undo it.
     * Asked per layer rather than of the control as a whole: with one shared
     * control, "something is already showing" was true as soon as ANY tool had
     * turned the mask on, so the second plugin to open never got the mode it
     * asked for.
     */
    async enableCellLayer(preference, name = null) {
        if (!this.control) return;
        const layer = name ? this.seaDragonViewer.getCellLayer?.(name) : null;
        if (layer ? layer.mode !== "none" : this.mode !== "none") return;

        const wanted = preference === 'centroids' ? 'centroids'
            : this.config?.cellLayer || null;
        const canOutline = this.canDrawOutlines();
        const canCentroid = this.canDrawCentroids();
        const onMask = this.maskMode(preference);

        // A mask that is still converting is not a project without a mask.
        // Standing centroids in for it draws a different representation of the
        // same cells, silently, for however long the job runs -- and a tool that
        // asked for the mask asked because cell SHAPE is what it is showing, so
        // the substitute is the wrong picture rather than a rougher one. Nothing
        // is turned on here: whoever asked shows the wait (see Cell Explorer's
        // panel), and adoptSegmentation turns the layer on when the pyramid
        // lands. A user who would rather not wait can say so, which is what
        // fallBackToCentroids is for.
        if (wanted !== 'centroids' && !canOutline && this.maskPending()) {
            this.seaDragonViewer.cellLayerAwaitingMask = true;
            return;
        }

        // Segmentation first whenever it is wanted and ready: it shows the real
        // cell shape, and a user who supplied a mask supplied it to be used.
        const target = (wanted !== 'centroids' && canOutline) ? onMask
            : canCentroid ? "centroids"
            : canOutline ? onMask
            : null;
        if (!target) return;

        await this.selectMode(target);

        // Set after the switch, which clears it: selectMode treats a click as a
        // user decision, and this one was not. Centroids reached here despite a
        // mask being wanted means there is no mask coming at all -- a pending
        // one returned above -- but the project can still gain one from the edit
        // page mid-session, and main.js swaps the drawing over when it does.
        if (this.mode === "centroids" && wanted !== 'centroids' && !canOutline) {
            this.seaDragonViewer.centroidsFromFallback = true;
        }
    }

    /**
     * Draw centroids for now, and take the mask when it arrives.
     *
     * The way out of the wait above, for somebody who would rather see roughly
     * where the cells are than nothing at all while a long conversion finishes.
     * Deliberately marked as a fallback rather than as a choice: it is standing
     * in for a mask that is still coming, so adoptSegmentation swaps the drawing
     * over when the pyramid lands, exactly as it would have without the wait.
     *
     * @returns whether there were centroids to fall back to.
     */
    async fallBackToCentroids() {
        if (!this.canDrawCentroids()) return false;
        this.seaDragonViewer.cellLayerAwaitingMask = false;
        await this.selectMode("centroids");
        this.seaDragonViewer.centroidsFromFallback = true;
        return true;
    }

    /**
     * How to draw the mask for a plugin that asked for `preference`.
     *
     * Filled only when the plugin wants it AND this mask can do it -- a pyramid
     * written already reduced to boundaries has no interior to fill, so asking
     * for filled there has to land on outlines rather than on a mode the
     * control itself has disabled.
     */
    maskMode(preference) {
        return preference === 'filled' && this.canDrawFilled() ? "filled" : "outlines";
    }

    /**
     * @function ownerMaskPreference - how the plugin currently holding the cell
     * layer would like the mask drawn, or null when nothing holds it.
     *
     * Asked of the viewer rather than of a named plugin, the same way
     * currentFilter() is -- core never learns which plugins exist. main.js puts
     * the preference on the provider when the layer is claimed.
     *
     * This exists for the paths that turn the mask on WITHOUT a plugin
     * activating: a pyramid that finishes converting minutes into a session is
     * the one that matters. That used to hardcode outlines, so a project whose
     * mask was attached from the edit page came up as outlines for the rest of
     * the session however the active tool wanted to draw it.
     */
    ownerMaskPreference() {
        return this.seaDragonViewer?.cellLayer?.preferredCellMode || null;
    }
}
