/**
 * FigureCaptureDock - the whole of Figure Builder's in-viewer chrome.
 *
 * There is no sidebar panel any more. Figure Builder started with one because
 * every plugin has one, and it was the wrong home for all of it: capturing is
 * something you do WHILE looking at the image, and a panel three hundred pixels
 * to the left is a glance away from the thing being judged. Splitting the
 * controls between the two -- capture on the image, "which figure?" in the
 * sidebar -- was worse than either, because the two halves of one decision were
 * in two places. So everything is here: the mode toggle, the instructions, the
 * captures bin for this image, the way through to the canvas, the
 * borrowed-viewer session that reopening a panel starts, and the way out.
 *
 * What is NOT here any more is "Capture into". The strip used to carry a figure
 * name and a + beside it, so that capturing demanded an answer to "which
 * figure?" before the user had decided which regions were worth keeping. Every
 * capture now lands in the bin (figureCaptureBin.js) and the question is asked
 * once, on the way to the canvas, by figureDestinationPicker.js. The strip's
 * foot is therefore about the captures themselves: which of them travel, and
 * which of them go.
 *
 * ## Two selections, and they are not the same one
 *
 * Clicking a thumbnail AIMS: it flies the viewer back to that region and locks
 * the shutter onto it, which is how "the same field under different channels"
 * is reached. One capture at a time, and it is about the image.
 *
 * The tick in the corner is INCLUSION: which captures go to a figure next, and
 * which ones Delete acts on. Many at a time, and it is about the bin. One
 * control doing both would mean that going back to look at a region also
 * changed what was about to be added -- two answers to one click.
 *
 * Mounted as a sibling of #openseadragon inside #openseadragon_wrapper -- the
 * placement miniMap.js documents: OSD binds its mouse tracker to
 * #openseadragon, so clicks on this chrome never reach the viewer and nothing
 * here needs stopPropagation. Top-right because core's own furniture is
 * elsewhere: project label top-left, overview lens bottom-left, channel legend
 * bottom-right. The legend is the one that matters -- it is in the same column
 * as this, so the dock measures the room above it and caps itself there rather
 * than growing down through it as the strip fills up. See roomFor().
 *
 * The corner is not always empty, though: a sample in a dataset has core's
 * Previous/Next chip there. Core marks chrome like that with
 * `data-viewer-furniture`, and the dock starts below whatever marked box sits
 * in its top-right corner (see topFor()) -- measured, never named, and
 * re-measured when the chip turns up after the dock, which it may: the chip
 * waits on its own fetch.
 *
 * Everything here is built in JavaScript rather than rendered into a panel slot
 * for one reason: core has no slot over the image, and adding one to
 * index.html for a single plugin would put a plugin-shaped hole in a template
 * every build renders. What a plugin creates it may also style, so the classes
 * are all `fb-` and tests/test_plugin_css_boundary.py stays satisfied.
 *
 * WHERE CORE HAS A CANVAS LAYOUT (services/canvasLayout.js) the dock asks to
 * be docked in it -- `data-canvas-dock="top-right"` -- and core places it:
 * below the dataset chip, clear of the depth strip and the section panes, the
 * legend's room kept below it, and a 3-D control in the same corner stacked
 * under it rather than drawn over it. `layout()` then stands back; its own
 * measuring (topFor / roomFor) is what the dock falls back on where there is
 * no such layout.
 */
class FigureCaptureDock {

    /** The one-key shortcut. C for capture; nothing in core or in the other
     *  plugins binds a bare letter, which is checked in the probe rather than
     *  assumed. */
    static get SHORTCUT() { return "c"; }

    /** Whether the strip is open. A property of this browser and this person's
     *  habits, like the current figure -- not of the figure or the project. */
    static get STORAGE_KEY() { return "plexora.figure_builder.stripOpen"; }

    /** The dock's inset from the top of the viewer, matching `top` in the
     *  stylesheet; and the clearance it keeps from whatever is below it. */
    static get MARGIN() { return 12; }
    static get GAP() { return 10; }
    /** The clearance under core furniture the dock is stacked below. Tighter
     *  than GAP: the two read as one column of corner controls. */
    static get STACK_GAP() { return 6; }
    /** How far down the top edge a marked box may start and still count as
     *  sitting in the dock's corner rather than further down the canvas. */
    static get CORNER_BAND() { return 48; }

    /**
     * The least the dock may be squeezed to, in pixels.
     *
     * On a short window under a tall channel legend there is not enough room
     * for both, and something has to give. It is this: about the orb, the
     * strip's header and a glimpse of the list. A dock squeezed below that is
     * one the user cannot capture with at all, which is worse than a dock that
     * overlaps a legend in the one case where nothing else fits.
     */
    static get MIN_HEIGHT() { return 168; }

    /** Core's channel legend: bottom-right of the same wrapper the dock hangs
     *  in, and the only thing the dock can collide with. Read for its geometry
     *  and never touched -- it is core's element, and this is a plugin. */
    static get OBSTACLE_ID() { return "viewer_channel_legend"; }

    /**
     * How tall the dock may be.
     *
     * The strip grows with every capture, and left to itself it grew straight
     * down into the channel legend -- which is `pointer-events: none`, so the
     * captures underneath it stayed clickable and the two just illegibly
     * overlapped. Rather than a fixed cap (wrong on every window that is not
     * the one it was chosen on), the dock takes the room that is actually free
     * above whatever occupies the corner below it.
     *
     * Pure so the arithmetic can be checked without a browser.
     *
     * @param {number} hostHeight the viewer wrapper's height.
     * @param {?number} obstacleTop the top of the thing below, in the same
     *        coordinates, or null when there is nothing there.
     */
    static roomFor(hostHeight, obstacleTop, top = FigureCaptureDock.MARGIN) {
        const margin = FigureCaptureDock.MARGIN;
        const floor = (obstacleTop === null || obstacleTop === undefined)
            ? hostHeight - margin
            : obstacleTop - FigureCaptureDock.GAP;
        return Math.max(FigureCaptureDock.MIN_HEIGHT, Math.round(floor - top));
    }

    /**
     * Where the dock's top edge goes: MARGIN, or just below the lowest marked
     * box that starts in the top band on the right half -- the dataset
     * chip. Pure, over boxes in the wrapper's coordinates.
     *
     * @param {number} hostWidth the viewer wrapper's width.
     * @param {Array<{top:number,bottom:number,left:number,right:number}>} boxes
     */
    static topFor(hostWidth, boxes) {
        let top = FigureCaptureDock.MARGIN;
        for (const box of boxes || []) {
            if (box.top > FigureCaptureDock.CORNER_BAND) continue;
            if ((box.left + box.right) / 2 < hostWidth / 2) continue;
            top = Math.max(top, Math.round(box.bottom + FigureCaptureDock.STACK_GAP));
        }
        return top;
    }

    /**
     * Is this keystroke the capture shortcut?
     *
     * A bare letter, so the guards are the whole of it: no modifier chord (Cmd-C
     * is copy and always will be), and nothing while somebody else has the
     * keyboard -- a field being typed into (otherwise naming a figure "cell
     * cores" toggles capture mode four times) or a modal dialog, which traps
     * focus but not keydown. See FigureCaptureTool.standDown.
     */
    /** The band the dock holds beside the depth strip (canvasLayout's
     *  `--plx-band-<id>`, which figure_builder.css places it by). */
    static get EDGE_BAND() { return "figure_builder-dock"; }

    /** Its margin from the canvas's edge. */
    static get EDGE_MARGIN() { return 12; }

    /** How long it glides between the corner and the edge (ms). */
    static get GLIDE_MS() { return 220; }

    static isShortcut(event) {
        if (!event || event.metaKey || event.ctrlKey || event.altKey) return false;
        if (typeof event.key !== "string") return false;
        if (event.key.toLowerCase() !== FigureCaptureDock.SHORTCUT) return false;
        return !FigureCaptureTool.standDown();
    }

    /**
     * @param {object} handlers onToggleCapture, onSelectCapture(id),
     *        onRemoveCapture(id), onToggleCheck(id), onCheckAll(bool),
     *        onDeleteChecked, onOpenCanvas, onUpdatePanel, onCancelEdit,
     *        onClose.
     */
    constructor(handlers) {
        this.handlers = handlers || {};
        this.root = null;
        this.open = this.readOpen();
        this._onKeyDown = (event) => {
            if (!FigureCaptureDock.isShortcut(event)) return;
            event.preventDefault();
            this.handlers.onToggleCapture?.();
        };
        this._onResize = () => this.layout();
        //: Watches the legend, which changes height whenever a channel is
        //: turned on or off -- a plugin cannot hear core's channel events, and
        //: the box changing is the thing that actually matters here.
        this._watch = null;
        //: Watches the wrapper's children, for core furniture that mounts
        //: after the dock (the dataset chip waits on a fetch).
        this._arrivals = null;
        //: Where the dock is (settle): "corner", core's top-right dock; or
        //: "edge" -- open beside a band down the right edge (core's depth
        //: strip on a z-stack, a section pane), the OUTERMOST band itself, so
        //: the image's own controls stay next to the image and the builder is
        //: at the edge. Folded to its head it gives the edge back.
        //: `_edgeSize` is the band it holds.
        this.where = null;
        this._edgeSize = 0;
        this._releaseEdge = null;
        this._edgeWatch = null;
        this._unplace = null;
        this._onLayout = () => this.settle();
    }

    /** Whether something other than the dock (`own` px of it) holds a band
     *  on the canvas's right edge (core's canvasLayout). */
    static besideBand(own = 0) {
        const insets = window.PlexoraCanvasLayout?.insets?.();
        return Boolean(insets) && insets.right - (own || 0) > 0;
    }

    // -- lifecycle -------------------------------------------------------

    mount() {
        const host = this.host();
        if (this.root || !host) return false;

        const root = document.createElement("div");
        root.className = "fb-dock";
        // Guided Tutorials points at the dock and its controls by these names
        // (../tutorials/figures.yaml).
        root.setAttribute("data-guide", "figure_builder.dock");
        // Core's canvas popups (the dataset thumbnail grid) read this to keep
        // off the dock without core naming a plugin class.
        root.setAttribute("data-viewer-furniture", "");
        // Placed by core's canvas layout, where there is one (settle): the
        // top-right corner, just after core's own dataset chip (order 0), or
        // open beside a band down the right edge, a band of its own outside it.
        // Folded to its head when the corner runs out of room (a short
        // window, a tall section pane), opened again when the room returns;
        // the user's own open/closed choice is kept apart from this.
        root.setAttribute("data-canvas-collapsible", "");
        root.addEventListener("plexora:canvas-collapse", (event) => {
            this.folded = Boolean(event.detail?.collapsed);
            this.applyOpen();
        });
        root.innerHTML = `
            <div class="fb-dock-head">
                <div class="fb-dock-caption" data-role="caption"></div>
                <button class="fb-orb" type="button" data-role="orb" data-guide="figure_builder.capture"
                        aria-pressed="false" title="Capture mode (C)">
                    <span class="fas fa-crop-simple" aria-hidden="true"></span>
                    <span class="fb-visually-hidden">Capture mode</span>
                </button>
                <button class="fb-dock-close" type="button" data-role="close"
                        title="Close Figure Builder">
                    <span class="fas fa-xmark" aria-hidden="true"></span>
                    <span class="fb-visually-hidden">Close Figure Builder</span>
                </button>
            </div>

            <p class="fb-dock-error" data-role="error" hidden></p>

            <section class="fb-strip" data-role="strip" data-guide="figure_builder.captures">
                <button class="fb-strip-toggle" type="button" data-role="collapse"
                        aria-expanded="true">
                    <span class="fas fa-chevron-down fb-strip-chevron" aria-hidden="true"></span>
                    <span class="fb-strip-title">Captures</span>
                    <span class="fb-strip-count" data-role="count">0</span>
                </button>
                <div class="fb-strip-body">
                    <div class="fb-strip-scroll" data-role="scroll">
                        <div class="fb-strip-items" data-role="items"></div>
                        <button class="fb-strip-nav is-up" type="button" data-role="scrollUp"
                                title="Earlier captures" aria-label="Earlier captures" tabindex="-1" hidden>
                            <span class="fas fa-chevron-up" aria-hidden="true"></span>
                        </button>
                        <button class="fb-strip-nav is-down" type="button" data-role="scrollDown"
                                title="More captures" aria-label="More captures" tabindex="-1" hidden>
                            <span class="fas fa-chevron-down" aria-hidden="true"></span>
                        </button>
                    </div>
                    <p class="fb-strip-empty" data-role="empty">Nothing captured yet.
                        Everything you take is kept here until you put it in a figure.</p>
                    <div class="fb-strip-foot">
                        <div class="fb-strip-bulk" data-role="bulk">
                            <button class="fb-strip-link fb-strip-filter" type="button"
                                    data-role="onlyBookmarked" aria-pressed="false"
                                    title="Show only the bookmarked views (M in the viewer bookmarks one)">
                                <span class="fas fa-bookmark" aria-hidden="true"></span>
                                <span class="fb-visually-hidden">Bookmarked only</span>
                            </button>
                            <button class="fb-strip-link" type="button" data-role="checkAll"
                                    title="Tick every capture">All</button>
                            <button class="fb-strip-link" type="button" data-role="checkNone"
                                    title="Untick every capture">None</button>
                            <button class="fb-strip-trash" type="button" data-role="deleteChecked"
                                    title="Discard the ticked captures">
                                <span class="fas fa-trash" aria-hidden="true"></span>
                                <span data-role="deleteCount"></span>
                                <span class="fb-visually-hidden">Discard the ticked captures</span>
                            </button>
                        </div>
                        <span class="fb-strip-meta" data-role="meta"></span>
                        <button class="fb-strip-go" type="button" data-role="canvas"
                                data-guide="figure_builder.canvas"></button>
                    </div>
                </div>
            </section>

            <section class="fb-dock-edit" data-role="edit" hidden>
                <div class="fb-dock-edit-head">
                    <span class="fas fa-arrow-rotate-left" aria-hidden="true"></span>
                    <span>Editing <strong data-role="editLabel"></strong></span>
                </div>
                <p class="fb-dock-edit-body">The viewer is showing this panel's captured
                    view, and the outline on the image is where its edges are. Adjust the
                    channels, contrast and overlays as usual, drag the outline to reframe,
                    then update the panel &mdash; or cancel to put the viewer back. Your
                    project's own saved channels are not touched either way.</p>
                <div data-role="editNotes"></div>
                <div class="fb-dock-edit-actions">
                    <button class="fb-strip-go" type="button" data-role="editUpdate">Update panel</button>
                    <button class="fb-strip-figure" type="button" data-role="editCancel">Cancel</button>
                </div>
            </section>`;

        // Delegated: the items are rebuilt on every capture, so handlers bound
        // to them would be rebound continuously and leak the ones replaced.
        root.addEventListener("click", (event) => this.clicked(event));
        host.appendChild(root);
        this.root = root;
        this.bindScroll();
        this.settle();
        window.addEventListener("plexora:canvas-layout", this._onLayout);
        this.applyOpen();
        this.layout();
        // Opening the builder closes core's dataset thumbnail strip if it is
        // down: the two share the viewer's top-right corner, and the builder
        // is what the user just asked for. A click on the tool already does
        // this (the strip closes on any press outside it); a shortcut does
        // not, which is why it is said here, once, where the builder appears.
        window.PlexoraDatasetStrip?.close?.();

        // On the document, not on the dock: a shortcut that only worked while
        // the pointer was over a 150px strip would be a shortcut nobody found.
        document.addEventListener("keydown", this._onKeyDown);
        window.addEventListener("resize", this._onResize);
        this.watchObstacle();
        if (typeof MutationObserver === "function") {
            this._arrivals = new MutationObserver(() => this.layout());
            this._arrivals.observe(host, { childList: true });
        }
        return true;
    }

    unmount() {
        window.removeEventListener("plexora:canvas-layout", this._onLayout);
        this.releaseEdge();
        this._unplace = null;
        this.where = null;
        this._scrollWatch?.disconnect();
        this._scrollWatch = null;
        document.removeEventListener("keydown", this._onKeyDown);
        window.removeEventListener("resize", this._onResize);
        this._watch?.disconnect();
        this._watch = null;
        this._arrivals?.disconnect();
        this._arrivals = null;
        this.root?.remove();
        this.root = null;
    }

    destroy() {
        this.unmount();
    }

    // -- where it is ------------------------------------------------------

    /**
     * Put the dock where it belongs now, gliding there from where it was:
     * open beside a band down the right edge, the edge (a band of its own);
     * otherwise -- folded, or nothing on that edge -- core's top-right
     * corner. Moved, never built again.
     */
    settle() {
        const root = this.root;
        if (!root) return;
        const layout = window.PlexoraCanvasLayout;
        const edge = Boolean(layout?.reserve) && this.open && !this.folded
            && FigureCaptureDock.besideBand(this.where === "edge" ? this._edgeSize : 0);
        const where = edge ? "edge" : "corner";
        if (where === this.where) {
            if (edge) this.reserveEdge();
            return;
        }
        const before = this.where ? root.getBoundingClientRect() : null;
        this.where = where;
        root.classList.toggle("is-edge", edge);
        if (edge) {
            const unplace = this._unplace;
            this._unplace = null;
            unplace?.();
            this.reserveEdge();
        } else {
            this.releaseEdge();
            this._unplace = layout?.place?.(root, { corner: "top-right", order: 5 }) || null;
        }
        this.layout();
        if (before) this.glideFrom(before);
    }

    /** From `before` (its last box) to where it is now, hung by its top-right
     *  corner, as it is in both places. Still under reduced motion. */
    glideFrom(before) {
        const root = this.root;
        if (!root || typeof root.animate !== "function") return;
        if (document.documentElement.classList.contains("plx-reduced-motion")
                || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) return;
        const now = root.getBoundingClientRect();
        const dx = before.right - now.right;
        const dy = before.top - now.top;
        if (Math.abs(dx) < 1 && Math.abs(dy) < 1) return;
        root.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "translate(0, 0)" }],
            { duration: FigureCaptureDock.GLIDE_MS, easing: "cubic-bezier(0.2, 0, 0, 1)" });
    }

    /** The outermost band on the right edge, as wide as the dock and its
     *  margin: the depth strip and the section pane step in beside it. */
    reserveEdge() {
        // As wide as its head (the caption, the orb, the close): the list
        // below is stretched to it, so it is set, not measured from the list,
        // which takes whatever width it is given.
        const head = this.el("caption")?.parentElement || null;
        // Its own width, not the one the last setting held it to.
        if (this.root) this.root.style.width = "";
        const width = Math.ceil(head?.getBoundingClientRect?.().width || 0) || 180;
        if (this.root) this.root.style.width = `${width}px`;
        const size = width + FigureCaptureDock.EDGE_MARGIN;
        if (size === this._edgeSize && this._releaseEdge) return;
        this._edgeSize = size;
        this._releaseEdge = window.PlexoraCanvasLayout?.reserve?.(FigureCaptureDock.EDGE_BAND,
            { edge: "right", size, order: -10 }) || null;
        // Again when the head changes (its caption is redrawn on arming).
        if (!this._edgeWatch && typeof ResizeObserver === "function" && head) {
            this._edgeWatch = new ResizeObserver(() => {
                if (this.where === "edge" && this.root) this.reserveEdge();
            });
            this._edgeWatch.observe(head);
        }
    }

    /** The edge given back: the strip and the pane step out again. */
    releaseEdge() {
        if (this.root) this.root.style.width = "";
        this._edgeWatch?.disconnect();
        this._edgeWatch = null;
        this._releaseEdge?.();
        this._releaseEdge = null;
        this._edgeSize = 0;
    }

    get mounted() {
        return Boolean(this.root);
    }

    // -- how much room there is ------------------------------------------

    /** The wrapper the dock and the legend both hang in. */
    host() {
        return document.getElementById("openseadragon_wrapper");
    }

    obstacle() {
        return document.getElementById(FigureCaptureDock.OBSTACLE_ID);
    }

    /** Whether core's canvas layout has taken the dock into one of its docks. */
    docked() {
        return Boolean(this.root?.parentElement?.classList?.contains("plx-canvas-dock"));
    }

    /**
     * Give the dock the height that is actually free above the legend.
     *
     * A max-height rather than a height: the dock is still only as tall as what
     * is in it, and this is the ceiling the strip's scroll starts at.
     */
    layout() {
        const host = this.host();
        if (!this.root || !host?.getBoundingClientRect) return;
        // Placed by core's canvas layout -- its dock, or the band it holds --
        // which decides where and how tall.
        if (this.docked() || this.where === "edge") {
            this.root.style.top = "";
            this.root.style.maxHeight = "";
            return;
        }
        const bounds = host.getBoundingClientRect();

        const legend = this.obstacle();
        const box = legend?.getBoundingClientRect?.();
        // A legend with no height is one core has emptied or hidden, and a hidden
        // obstacle is not one: measuring it anyway would cap the dock against a
        // rectangle nobody can see.
        const legendTop = box && box.height ? box.top - bounds.top : null;

        const corner = [];
        for (const el of host.querySelectorAll?.("[data-viewer-furniture]") || []) {
            if (el === this.root) continue;
            const r = el.getBoundingClientRect?.();
            if (!r || !(r.width * r.height > 0)) continue;
            corner.push({
                top: r.top - bounds.top, bottom: r.bottom - bounds.top,
                left: r.left - bounds.left, right: r.right - bounds.left,
            });
        }
        const top = FigureCaptureDock.topFor(bounds.width, corner);

        this.root.style.top = top + "px";
        this.root.style.maxHeight = FigureCaptureDock.roomFor(bounds.height, legendTop, top) + "px";
    }

    /**
     * Re-measure when the legend's box changes.
     *
     * Through a ResizeObserver rather than by listening to core: the legend is
     * redrawn on channel changes and on colour changes, and binding to those
     * events would be a plugin reaching into core's event vocabulary for a fact
     * it can observe directly. Guarded, because the probes' synthetic window
     * does not have one and neither does every browser this may meet.
     */
    watchObstacle() {
        const legend = this.obstacle();
        if (this._watch || !legend || typeof ResizeObserver !== "function") return;
        this._watch = new ResizeObserver(() => this.layout());
        this._watch.observe(legend);
    }

    el(role) {
        return this.root?.querySelector(`[data-role="${role}"]`) || null;
    }

    // -- the list's scroll -------------------------------------------------

    /**
     * No scrollbar on the list -- in a strip 158px wide over the image it was
     * the loudest thing in it. The wheel and a trackpad scroll it as ever
     * (and stop at its ends rather than passing on to the page); each end
     * fades and shows an arrow only while there is more that way, the same
     * as core's saved views tray.
     */
    bindScroll() {
        const items = this.el("items");
        if (!items) return;
        let frame = 0;
        items.addEventListener("scroll", () => {
            if (frame) return;
            frame = requestAnimationFrame(() => {
                frame = 0;
                this.edges();
            });
        });
        if (typeof ResizeObserver === "function") {
            this._scrollWatch = new ResizeObserver(() => this.edges());
            this._scrollWatch.observe(items);
        }
        this.edges();
    }

    /** The arrows and the fades: at an end only while there is more there. */
    edges() {
        const items = this.el("items");
        const scroll = this.el("scroll");
        if (!items || !scroll) return;
        const max = Math.max(0, items.scrollHeight - items.clientHeight);
        const above = items.scrollTop > 1;
        const below = items.scrollTop < max - 1;
        scroll.classList.toggle("has-above", above);
        scroll.classList.toggle("has-below", below);
        const up = this.el("scrollUp");
        const down = this.el("scrollDown");
        if (up) up.hidden = !above;
        if (down) down.hidden = !below;
    }

    /** A page along the list: what shows, less one capture kept in view. */
    page(direction) {
        const items = this.el("items");
        if (!items) return;
        const step = items.firstElementChild?.offsetHeight || 0;
        const reduced = document.documentElement.classList.contains("plx-reduced-motion")
            || window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
        items.scrollBy({ top: direction * Math.max(step, items.clientHeight - step),
                         behavior: reduced ? "auto" : "smooth" });
    }

    // -- events ----------------------------------------------------------

    clicked(event) {
        const target = event.target.closest("[data-role]");
        const role = target?.dataset.role;
        const id = () => event.target.closest("[data-capture-id]")?.dataset.captureId;
        if (role === "scrollUp" || role === "scrollDown") {
            this.page(role === "scrollUp" ? -1 : 1);
        } else if (role === "orb") {
            this.handlers.onToggleCapture?.();
        } else if (role === "close") {
            this.handlers.onClose?.();
        } else if (role === "collapse") {
            // Folded by the layout, the button opens it: what the user sees
            // is closed, whatever their saved choice says.
            if (this.folded) {
                this.folded = false;
                this.setOpen(true);
            } else {
                this.setOpen(!this.open);
            }
        } else if (role === "remove") {
            // Nested inside the item, so `closest` finds this one first --
            // which is what stops discarding a capture from also selecting it
            // and flying the viewer to a region that is about to be gone.
            const captureId = id();
            if (captureId) this.handlers.onRemoveCapture?.(captureId);
        } else if (role === "check") {
            // Nested inside the item like the × is, and found first by
            // `closest` for the same reason: ticking a capture must not also
            // fly the viewer off to the region it marks.
            const captureId = id();
            if (captureId) this.handlers.onToggleCheck?.(captureId);
        } else if (role === "select") {
            const captureId = id();
            if (captureId) this.handlers.onSelectCapture?.(captureId);
        } else if (role === "onlyBookmarked") {
            this.handlers.onToggleBookmarked?.();
        } else if (role === "checkAll") {
            this.handlers.onCheckAll?.(true);
        } else if (role === "checkNone") {
            this.handlers.onCheckAll?.(false);
        } else if (role === "deleteChecked") {
            this.handlers.onDeleteChecked?.();
        } else if (role === "canvas") {
            this.handlers.onOpenCanvas?.();
        } else if (role === "editUpdate") {
            this.handlers.onUpdatePanel?.();
        } else if (role === "editCancel") {
            this.handlers.onCancelEdit?.();
        }
    }

    readOpen() {
        try {
            return window.localStorage.getItem(FigureCaptureDock.STORAGE_KEY) !== "0";
        } catch (error) {
            // Private-browsing modes throw rather than answering. Defaulting to
            // open is the recoverable direction: a strip nobody wanted is one
            // click away from gone, a strip nobody can find is not.
            return true;
        }
    }

    setOpen(open) {
        this.open = Boolean(open);
        try {
            window.localStorage.setItem(FigureCaptureDock.STORAGE_KEY, this.open ? "1" : "0");
        } catch (error) {
            /* see readOpen */
        }
        this.applyOpen();
    }

    applyOpen() {
        if (!this.root) return;
        const shown = this.open && !this.folded;
        this.root.classList.toggle("is-collapsed", !shown);
        this.el("collapse")?.setAttribute("aria-expanded", String(shown));
        // Open beside the depth strip it takes the edge; folded it gives it back.
        this.settle();
    }

    // -- rendering -------------------------------------------------------

    /**
     * @param {object} state armed, meta, error, editing ({label, notes} or
     *        null), selected (the AIMED capture), and
     *        captures: [{id, url, caption, checked, unsaved}].
     */
    render(state) {
        if (!this.root) return;
        const armed = Boolean(state.armed);
        const editing = state.editing || null;

        this.root.classList.toggle("is-armed", armed);
        // The capture half stands down while the viewer is showing a panel's
        // borrowed scene: a capture taken then would be a panel of somebody
        // else's view, and nothing on screen would say so.
        this.root.classList.toggle("is-editing", Boolean(editing));

        const orb = this.el("orb");
        if (orb) {
            orb.setAttribute("aria-pressed", String(armed));
            orb.setAttribute("title", armed ? "Leave capture mode (C)" : "Capture mode (C)");
        }

        // The instructions the sidebar used to carry, kept because they are the
        // only place the modifiers are written down -- but only while the mode
        // they describe is on, and never as a block that covers the image.
        const caption = this.el("caption");
        if (caption) {
            // Both letters are read off the classes that own them rather than
            // written out here, so a key that moves cannot leave the only
            // written record of it pointing at the old one.
            const shoot = FigureCaptureTool.SHOOT_KEY.toUpperCase();
            const mode = FigureCaptureDock.SHORTCUT.toUpperCase();
            caption.innerHTML = armed
                ? 'Drag the frame to move it, drag the image to redraw it. '
                  + '<kbd>Shift</kbd> square · <kbd>Space</kbd> pan · '
                  + `<kbd>${shoot}</kbd> capture · <kbd>Esc</kbd> exit`
                : `Capture <kbd>${mode}</kbd>`;
        }

        const error = this.el("error");
        if (error) {
            error.textContent = state.error || "";
            error.hidden = !state.error;
        }

        const strip = this.el("strip");
        if (strip) strip.hidden = Boolean(editing);
        const edit = this.el("edit");
        if (edit) edit.hidden = !editing;
        if (editing) this.renderEdit(editing);

        const all = state.captures || [];
        // The Bookmarked filter shows only those; each keeps its number,
        // which is the tag on its box out on the image.
        const captures = state.onlyBookmarked ? all.filter((capture) => capture.bookmarked) : all;
        const count = this.el("count");
        if (count) count.textContent = String(captures.length);
        const empty = this.el("empty");
        if (empty) {
            empty.hidden = captures.length > 0;
            empty.textContent = state.onlyBookmarked && all.length
                ? "No bookmarked views of this image. M in the viewer bookmarks one."
                : "Nothing captured yet. Everything you take is kept here until you put it in a figure.";
        }
        const filter = this.el("onlyBookmarked");
        if (filter) {
            filter.setAttribute("aria-pressed", String(Boolean(state.onlyBookmarked)));
            filter.classList.toggle("is-active", Boolean(state.onlyBookmarked));
        }

        const checked = captures.filter((capture) => capture.checked).length;

        const items = this.el("items");
        if (items) {
            const html = captures.map((capture, index) => {
                const escape = FigureSchema.escapeHtml;
                const classes = ["fb-strip-item"];
                if (capture.checked) classes.push("is-checked");
                // A capture the bin refused. Marked rather than hidden: it is
                // the one kind that exists only in this page, so it is also
                // the only one a reload would lose.
                if (capture.unsaved) classes.push("is-unsaved");
                if (capture.id === state.selected) classes.push("is-selected");
                // A bookmark (core's bookmarks tray): badged, and named by its label.
                if (capture.bookmarked) classes.push("is-bookmarked");
                const title = escape(capture.bookmarked && capture.label
                    ? `${capture.label} (bookmarked) · ${capture.caption || ""}` : capture.caption || "")
                    + (capture.unsaved ? " — not saved to your captures bin" : "");
                const badge = capture.bookmarked
                    ? '<span class="fb-strip-badge fas fa-bookmark" aria-hidden="true"></span>' : "";
                const image = capture.url
                    ? `<img src="${escape(capture.url)}" alt="" draggable="false">`
                    : '<span class="fb-strip-pending"></span>';
                // The whole item aims the shutter; the two buttons inside it
                // tick and discard, and `closest` finds them first. The number
                // matches the label on the box out on the image.
                return `<figure class="${classes.join(" ")}" data-role="select"
                                data-capture-id="${escape(capture.id)}"
                                title="${title} — click to go back and aim the shutter at it again">
                    ${image}
                    <button class="fb-strip-check" type="button" data-role="check"
                            aria-pressed="${capture.checked ? "true" : "false"}"
                            title="${capture.checked
                                ? "Do not add this one to a figure yet"
                                : "Add this one to a figure next"}">
                        <span class="fas fa-check" aria-hidden="true"></span>
                        <span class="fb-visually-hidden">Include in the next figure</span>
                    </button>
                    <span class="fb-strip-index">${(capture.index ?? index) + 1}</span>
                    ${badge}
                    <button class="fb-strip-remove" type="button" data-role="remove"
                            title="Discard this capture">
                        <span class="fas fa-xmark" aria-hidden="true"></span>
                        <span class="fb-visually-hidden">Discard</span>
                    </button>
                </figure>`;
            }).join("");
            // Redrawn on every tick, select and capture: keep the thumbnails
            // already shown rather than asking for each again
            // (FigureCanvas.replaceKeepingImages; plain markup where this runs
            // without the canvas's file).
            if (typeof FigureCanvas === "function") FigureCanvas.replaceKeepingImages(items, html);
            else items.innerHTML = html;
        }

        this.edges();

        // The bulk row is about a list, so it goes when there is no list.
        const bulk = this.el("bulk");
        if (bulk) bulk.hidden = captures.length === 0;
        const trash = this.el("deleteChecked");
        if (trash) trash.disabled = checked === 0;
        const trashCount = this.el("deleteCount");
        if (trashCount) trashCount.textContent = checked ? String(checked) : "";

        const meta = this.el("meta");
        if (meta) {
            meta.textContent = state.meta || "";
            meta.hidden = !state.meta;
        }

        // The one primary button, and the only place a figure is asked about.
        // The count is on it rather than in a line above it because the number
        // is what the press is going to act on -- "3" and "Figure Canvas" read
        // apart are two facts the user has to join up themselves.
        const go = this.el("canvas");
        if (go) {
            const escape = FigureSchema.escapeHtml;
            go.innerHTML = 'Figure Canvas'
                + (checked ? ` <span class="fb-strip-pill">${escape(String(checked))}</span>` : "")
                + ' <span class="fas fa-arrow-up-right-from-square" aria-hidden="true"></span>';
            go.title = checked
                ? `Choose a figure for ${checked === 1 ? "this capture" : "these " + checked + " captures"} — leaves the viewer`
                : "Open a figure on the Figure Canvas — leaves the viewer";
        }

        // The strip has just changed height, and the legend may have changed
        // too since the last look -- on a browser without a ResizeObserver this
        // is the only thing that would notice.
        this.watchObstacle();
        this.layout();
    }

    renderEdit(editing) {
        const label = this.el("editLabel");
        if (label) label.textContent = editing.label || "this panel";
        const notes = this.el("editNotes");
        if (notes) {
            notes.innerHTML = (editing.notes || [])
                .map((note) => `<p class="fb-dock-edit-note">${FigureSchema.escapeHtml(note)}</p>`)
                .join("");
        }
    }
}
