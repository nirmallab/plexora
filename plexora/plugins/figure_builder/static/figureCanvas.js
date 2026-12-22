/**
 * FigureCanvas - laying panels out on a page.
 *
 * Everything positional is in MILLIMETRES, converted to CSS pixels by exactly
 * one number (`scale`) at the moment of drawing. Nothing is ever stored in
 * pixels. That is what makes zooming free, what makes the same figure lay out
 * identically on a different monitor, and what makes "4 mm gutter" mean 4 mm in
 * the exported PDF rather than 4 mm on whichever screen it was nudged into
 * place on.
 *
 * Panels are cached preview rasters -- <img> elements, one HTTP request each,
 * made once: a render rebuilds the markup around them and keeps the pictures
 * (`replaceKeepingImages`).
 * Never live viewers: a figure with a hundred panels would otherwise be a
 * hundred WebGL contexts and a hundred tile queues, and the browser stops
 * responding long before the figure is finished. Editing a panel's SCENE hands
 * off to the one live viewer (see onEditPanel).
 *
 * ## Drags are provisional until they are released
 *
 * A pointer move writes inline styles and nothing else. One `move_panels`
 * operation is committed on release, which is what makes a drag of five
 * selected panels one undo step, and what keeps a save out of the pointer path
 * -- a request per mousemove would be hundreds of writes for one gesture whose
 * intermediate positions nobody wants.
 *
 * ## Snapping
 *
 * Candidate lines come from the page (edges, margins, centre) and from every
 * other panel (its three horizontal and three vertical lines). The threshold is
 * in SCREEN pixels, converted to mm per gesture: a fixed mm threshold is
 * unusably sticky zoomed in and useless zoomed out.
 */
class FigureCanvas {

    /** How close, in SCREEN pixels, snaps. */
    static get SNAP_PIXELS() { return 6; }

    /** Nudge distance in mm, and the coarse one with Shift. */
    static get NUDGE_MM() { return 0.5; }

    /** The color a new shape, line or arrow is drawn in. */
    static get DRAW_COLOR() { return "#ffffff"; }
    static get NUDGE_COARSE_MM() { return 5; }

    /** Smallest panel, in mm. Below this the handles overlap and it cannot be
     *  grabbed to make it bigger again. */
    static get MIN_SIZE_MM() { return 5; }

    /** The floor for a TEXT box, which is not the same problem.
     *
     *  A single 8 pt line is 8 x 1.2 x 25.4/72 = 3.39mm tall, so the 5mm floor
     *  would inflate every one-line caption by nearly half and make `autofit`
     *  fight the clamp on every commit. */
    static get MIN_TEXT_MM() { return 1; }

    /** The floor for a SHAPE, which is the text problem again in another form.
     *
     *  The picker offers a bar at 8:1 and a pill at 6:1, so a 30mm one is under
     *  4mm tall and the panel floor would inflate it the first time anybody
     *  touched a handle -- turning a rule into a lozenge with no way back. */
    static get MIN_SHAPE_MM() { return 1; }

    /** How wide a shape's invisible hit path is, in screen pixels.
     *
     *  Nine is the handle size and this is a shade more, because a 0.75pt
     *  outline is under a pixel wide and nobody can click a line they can
     *  barely see. Same trick, and same reason, as `.fb-stroke-hit`. */
    static get SHAPE_HIT_PX() { return 12; }

    /** Keys a focused sidebar widget owns (see `keyDown`). */
    static get WIDGET_KEYS() {
        return new Set(["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End",
                        "Enter", " ", "Delete", "Backspace", "Escape"]);
    }

    /** How far a duplicate or a paste lands from the original. Enough to see
     *  that there are two of something, small enough to still be next to it. */
    static get PASTE_OFFSET_MM() { return 4; }

    /** What `page.background` says instead of a colour. Matches
     *  `server/schema.TRANSPARENT`. */
    static get TRANSPARENT() { return "transparent"; }

    constructor(options) {
        this.state = options.state;
        this.api = options.api;
        this.figureId = options.figureId;
        // The object clipboard is per tab and outlives a routed page; what was
        // copied in another figure names sources this one does not have.
        if (typeof FigureClipboard !== "undefined") FigureClipboard.scope(this.figureId);
        this.onEditPanel = options.onEditPanel || (() => {});
        this.onSelectionChange = options.onSelectionChange || (() => {});
        //: Told when a drag starts and stops, so chrome that floats over the
        //: page can get out of the way of it. Not an event bus: there is one
        //: listener and it is the workspace that built this.
        this.onGesture = options.onGesture || (() => {});
        //: Told the live angle on every frame of a rotation drag, so the
        //: Transform panel can show it before anything is committed.
        this.onRotatePreview = options.onRotatePreview || (() => {});
        //: A drawing tool has placed something and the rail should stand down.
        this.onToolFinished = options.onToolFinished || (() => {});
        //: A one-line notice for the user (the workspace's toast).
        this.onNotice = options.onNotice || (() => {});
        //: Open the in-place editor on a text annotation. The editor lives in
        //: the overlay layer, which this does not own -- render() would destroy
        //: it mid-keystroke.
        this.onEditText = options.onEditText || (() => {});
        //: Open Edit Points on a shape. The workspace does it, because entering
        //: also reveals the sidebar the point tools live in.
        this.onEditPoints = options.onEditPoints || (() => {});
        //: The node editor entered, left, or changed which nodes are selected.
        //: None of that is a document change, so nothing else would ever tell
        //: the panel to redraw its Points section.
        this.onPointEditChange = options.onPointEditChange || (() => {});
        //: Tray panels have landed on the page. NOT a selection change -- see
        //: `placePanels` for why placing something no longer selects it -- so
        //: the tray needs telling separately that the panels it was holding
        //: have gone.
        this.onPlaced = options.onPlaced || (() => {});
        //: Panels have gone back to the tray (Remove from page), so Assets
        //: can show where they went.
        this.onRemoved = options.onRemoved || (() => {});
        //: The low-resolution badge on a panel was pressed. The workspace opens
        //: the explanation, which lives in the overlay this does not own.
        this.onResolution = options.onResolution || (() => {});

        this.pageEl = options.pageEl;
        this.surfaceEl = options.surfaceEl;
        this.guideEl = options.guideEl || null;

        this.scale = 96 / 25.4;
        this.pageId = null;
        this.selection = new Set();
        //: Which object the keyboard is on. Separate from the selection,
        //: because walking a row to find the panel you want is not the same as
        //: taking it -- and a cursor that selected as it moved would make Shift
        //: the only way to look at anything.
        this.focusId = null;
        //: {kind, items:[{kind, id, start}], origin, handle} while a gesture is
        //: in flight. Null the rest of the time, which is what every handler
        //: below tests instead of a set of booleans.
        this.gesture = null;
        //: The armed drawing tool -- "text", "line:<variant>" naming one of the
        //: lines card's five, or "shape:<id>" naming either a preset or a
        //: custom drawing mode -- and null for select. The bare names "line"
        //: and "arrow" are still accepted, because they are what the rail armed
        //: before the card existed. One-shot: see setTool.
        this.tool = null;
        //: What a drag may snap onto, from the View menu. Held here rather than
        //: read from a preference store on every pointer move.
        this.snapping = { guides: true, grid: false, gridMm: 5 };
        //: The two shape MODES. Both take the pointer outright while they run,
        //: and both are asked before the gesture machinery in every handler --
        //: they are the reason a press does not always mean select-or-draw.
        this.shapeDrawing = new FigureShapeDrawing({ canvas: this });
        this.pointEditor = new FigurePointEditor({ canvas: this });
        //: panel id -> a data URL to draw INSTEAD of the stored preview, while
        //: something is showing an unsaved picture of that panel. Quick Edit
        //: puts one here on every slider move so the panel keeps up with the
        //: slide-over, and takes it away again when the session ends.
        //:
        //: A map consulted at render time rather than an element patched once,
        //: because render() rebuilds the page from markup on every document
        //: change -- a patched <img> would be carried into the next unrelated
        //: edit's markup only while its `src` still matched what that markup
        //: asks for, and the panel would silently go back to the saved raster.
        this.previewOverrides = new Map();
    }

    // -- units -----------------------------------------------------------

    toPx(mm) { return mm * this.scale; }

    toMm(px) { return px / this.scale; }

    /**
     * The page being edited, or null when there is not one yet.
     *
     * Null is a real answer here rather than a defensive shrug: the canvas is
     * constructed and wired before `state.load()` has returned, and the View
     * menu draws the margins from this during that window. Every caller already
     * tests it -- `render`, `zoomToFit`, `drawMargins` -- so the one place that
     * has to know a document can be absent is this getter.
     */
    get page() {
        if (!this.state.document) return null;
        return FigureSchema.pageById(this.state.document, this.pageId);
    }

    // -- lifecycle -------------------------------------------------------

    setup() {
        // A panel's image that cannot be had is marked (not an inline onerror,
        // which the website's Content-Security-Policy does not run); an
        // image's error does not bubble, so it is caught on its way down.
        this.surfaceEl.addEventListener("error", (event) => {
            if (event.target instanceof HTMLImageElement && event.target.classList.contains("fb-panel-image")) {
                event.target.classList.add("fb-panel-image-missing");
            }
        }, true);
        this.surfaceEl.addEventListener("pointerdown", (event) => this.pointerDown(event));
        // Scoped to the sheet, and deliberately not folded into the window
        // listener below: that one owns the chords and the nudge, which act on
        // a SELECTION and should work wherever the focus is. This one owns
        // getting a selection in the first place, which is only meaningful
        // while the keyboard is actually on the page.
        this.surfaceEl.addEventListener("keydown", (event) => this.surfaceKeyDown(event));
        // On the window rather than on the surface: a fast drag leaves the
        // element behind, and a move handler bound to the panel stops firing
        // the moment the pointer outruns it.
        this._onMove = (event) => this.pointerMove(event);
        this._onUp = (event) => this.pointerUp(event);
        window.addEventListener("pointermove", this._onMove);
        window.addEventListener("pointerup", this._onUp);
        this._onKey = (event) => this.keyDown(event);
        window.addEventListener("keydown", this._onKey);
        // A scroll during a drag (the wheel, or the canvas following the
        // pointer) moves the surface under it: the rect cached for the drag
        // is read again on the next move. Capture, because scroll does not
        // bubble.
        this._onScroll = () => { if (this.gesture) this.gesture.rect = null; };
        document.addEventListener("scroll", this._onScroll, true);

        this.surfaceEl.addEventListener("dragover", (event) => {
            if (event.dataTransfer?.types.includes("text/x-plexora-panel")) event.preventDefault();
        });
        this.surfaceEl.addEventListener("drop", (event) => this.dropFromTray(event));
    }

    destroy() {
        window.removeEventListener("pointermove", this._onMove);
        window.removeEventListener("pointerup", this._onUp);
        window.removeEventListener("keydown", this._onKey);
        document.removeEventListener("scroll", this._onScroll, true);
        if (this._moveFrame && typeof cancelAnimationFrame === "function") cancelAnimationFrame(this._moveFrame);
    }

    // -- rendering -------------------------------------------------------

    setPage(pageId) {
        // The selection belongs to the page it was made on. Kept across a
        // switch, Delete, the arrow-key nudge and Align would act on objects
        // on a page nobody is looking at.
        const left = pageId !== this.pageId && this.selection.size > 0;
        this.pageId = pageId;
        if (left) this.selection.clear();
        this.render();
        if (left) this.onSelectionChange([]);
    }

    setScale(scale) {
        this.scale = Math.max(0.4, Math.min(20, scale));
        this.render();
    }

    zoomToFit(viewportEl) {
        const page = this.page;
        if (!page || !viewportEl) return;
        const margin = 48;
        // clientWidth INCLUDES the padding, and the scroll surface's left
        // padding is what holds the sheet clear of the floating rail and tray
        // -- two hundred and eighty pixels of it with the tray open. Fitting to
        // the padding box put the page that far off the right edge of the
        // window. Guarded because the layout probes drive this class with stub
        // elements that have no owner document.
        const view = viewportEl.ownerDocument?.defaultView;
        const box = view?.getComputedStyle ? view.getComputedStyle(viewportEl) : null;
        const pad = (name) => (box ? parseFloat(box[name]) || 0 : 0);
        const width = viewportEl.clientWidth - pad("paddingLeft") - pad("paddingRight");
        const height = viewportEl.clientHeight - pad("paddingTop") - pad("paddingBottom");
        this.setScale(Math.min(
            (width - margin) / page.size_mm.w,
            (height - margin) / page.size_mm.h));
    }

    render() {
        const page = this.page;
        if (!page) return;

        this.pageEl.style.width = this.toPx(page.size_mm.w) + "px";
        this.pageEl.style.height = this.toPx(page.size_mm.h) + "px";
        // A transparent page is drawn as the conventional checkerboard, from a
        // class rather than an inline colour: "transparent" as a CSS background
        // would show the dark app surface behind it, which reads as a black
        // page rather than as no page.
        const clear = page.background === FigureCanvas.TRANSPARENT;
        this.pageEl.classList.toggle("is-transparent", clear);
        this.pageEl.style.background = clear ? "" : page.background;

        const panels = FigureSchema.panelsOnPage(this.state.document, this.pageId);
        const labelStyle = this.state.document.settings.label_style;
        const annotations = Object.values(this.state.document.annotations)
            .filter((annotation) => annotation.page_id === this.pageId);

        // Whether the keyboard was ON the sheet, asked BEFORE the surface is
        // replaced: `innerHTML` destroys the focused element, and focus falls
        // back to <body> silently. A keyboard user walking a row of panels
        // would be dropped out of the page by the render their own arrow key
        // caused.
        const held = this.surfaceEl.contains(document.activeElement)
            && document.activeElement !== this.surfaceEl;

        // The markup is rebuilt; the PICTURES are not. See `replaceKeepingImages`.
        // A hidden object is not drawn, and keeps its place in the reading
        // order: hiding panel B leaves A and C lettered as they were, which is
        // what the exporter does too (compose.page_instructions).
        FigureCanvas.replaceKeepingImages(this.surfaceEl,
            panels.map((panel, index) => (panel.hidden ? ""
                : this.panelMarkup(panel, index, labelStyle))).join("")
            + annotations.filter((annotation) => !annotation.hidden)
                .map((annotation) => this.annotationMarkup(annotation)).join("")
            + this.selectionUnionMarkup()
            + this.selectionSizeMarkup());
        this.describeObjects();
        if (held) this.focusObject(this.focusId);
        this.clearGuides();
    }

    /**
     * Put new markup into `container`, keeping every picture already on screen.
     *
     * The sheet, the tray and the capture strip are drawn from markup on every document change,
     * every selection, every zoom step. Written with `innerHTML`, each of
     * those made a NEW `<img>` per panel: each one a fresh request for a
     * preview the page was already showing, and a white panel until it came
     * back and decoded. On the desktop that was a blink; on the website, where
     * every request is answered one at a time by the page's own Python, it
     * was a page of white rectangles after every drag. So the elements around
     * the pictures are rebuilt, as before, and the pictures are carried over:
     *
     *   - an `<img>` whose object and `src` are unchanged is MOVED into the new
     *     markup, its other attributes (a flip's transform) brought up to date.
     *     No request, no decode, no blank frame. One that failed to load is not
     *     kept, so a later render asks again, as it always did;
     *   - an `<img>` whose `src` changed (a new render revision, an override
     *     going away) keeps the OLD picture in its place until the new one has
     *     decoded, then swaps. The panel goes from one picture to the next and
     *     never through nothing -- which is what Quick Edit's Done, Apply
     *     Rendering and an undo all looked like before.
     *
     * The new markup is parsed in an inert `<template>` and its `src`s are
     * taken off before it is adopted, so a picture that is about to be
     * replaced by the one already on screen never starts a request at all.
     *
     * A swap is abandoned if something else wrote the stand-in's `src` in the
     * meantime (Quick Edit's live preview writes straight onto the element):
     * that picture is newer than the one being waited for.
     *
     * Falls back to `innerHTML` for a container that is not a real element --
     * the layout probes drive this class with stubs whose `innerHTML` is a
     * string.
     */
    static replaceKeepingImages(container, markup) {
        const doc = container && container.ownerDocument;
        if (!doc || typeof container.replaceChildren !== "function"
                || typeof doc.createElement !== "function") {
            container.innerHTML = markup;
            return;
        }
        const ownerOf = (img) => {
            const owner = img.closest("[data-panel-id], [data-annotation-id], [data-capture-id]");
            return owner ? (owner.dataset.panelId || owner.dataset.annotationId
                            || owner.dataset.captureId || "") : "";
        };
        const broken = (img) => img.complete && !img.naturalWidth;
        if (!FigureCanvas._swaps) FigureCanvas._swaps = new WeakMap();
        let pending = FigureCanvas._swaps.get(container);
        if (!pending) {
            pending = new Map();
            FigureCanvas._swaps.set(container, pending);
        }

        // What is on screen now: by object and picture, and per object the
        // picture it is SHOWING (loaded), which can stand in for a new one.
        const exact = new Map();
        const showing = new Map();
        for (const img of container.querySelectorAll("img")) {
            const owner = ownerOf(img);
            const src = img.getAttribute("src");
            if (src === null || broken(img)) continue;
            const key = owner + "\u0000" + src;
            if (!exact.has(key)) exact.set(key, img);
            if (owner && img.complete && !showing.has(owner)) showing.set(owner, img);
        }

        const template = doc.createElement("template");
        template.innerHTML = markup;
        const wanted = [];
        for (const img of template.content.querySelectorAll("img")) {
            const src = img.getAttribute("src");
            if (src === null) continue;
            img.removeAttribute("src");
            wanted.push([img, src]);
        }
        container.replaceChildren(template.content);

        const seen = new Set();
        for (const [img, src] of wanted) {
            const owner = ownerOf(img);
            seen.add(owner);
            const kept = exact.get(owner + "\u0000" + src);
            if (kept) {
                exact.delete(owner + "\u0000" + src);
                FigureCanvas._adoptAttributes(kept, img);
                img.replaceWith(kept);
                // This is the picture wanted now: a swap still on its way to a
                // different one is out of date.
                if (owner && pending.get(owner)?.src !== src) pending.delete(owner);
                continue;
            }
            const standIn = owner ? showing.get(owner) : null;
            const waiting = owner ? pending.get(owner) : null;
            if (standIn && waiting && waiting.src === src) {
                // Already on its way: the old picture stays up a little longer.
                showing.delete(owner);
                FigureCanvas._adoptAttributes(standIn, img);
                img.replaceWith(standIn);
                waiting.target = standIn;
                waiting.targetSrc = standIn.getAttribute("src");
                continue;
            }
            if (!standIn) {
                if (owner) pending.delete(owner);
                img.setAttribute("src", src);
                continue;
            }
            showing.delete(owner);
            FigureCanvas._adoptAttributes(standIn, img);
            img.replaceWith(standIn);
            // Off the page until it swaps, and a lazy image off the page never
            // loads: this one was on screen a moment ago, so it is wanted now.
            img.removeAttribute("loading");
            img.setAttribute("src", src);
            const entry = { img, src, target: standIn, targetSrc: standIn.getAttribute("src") };
            pending.set(owner, entry);
            const swap = () => {
                if (pending.get(owner) !== entry) return;
                pending.delete(owner);
                const target = entry.target;
                if (!target.isConnected || target.getAttribute("src") !== entry.targetSrc) return;
                FigureCanvas._adoptAttributes(img, target);
                target.replaceWith(img);
            };
            // `decode` where there is one, so the swap never shows a frame of
            // an undecoded image; an error swaps too, so a missing preview
            // still says so (marked here: off the page, the surface's error
            // listener does not see it).
            const failed = () => {
                img.classList.add("fb-panel-image-missing");
                swap();
            };
            if (typeof img.decode === "function") {
                img.decode().then(swap, () => (img.complete && !img.naturalWidth ? failed() : swap()));
            } else {
                img.addEventListener("load", swap, { once: true });
                img.addEventListener("error", failed, { once: true });
            }
        }
        for (const owner of Array.from(pending.keys())) {
            if (!seen.has(owner)) pending.delete(owner);
        }
    }

    /** Copy every attribute but `src` from `from` onto `to`, and drop the ones
     *  `from` does not have -- but keep the mark a failed load leaves, which
     *  belongs to the picture `to` is still showing. */
    static _adoptAttributes(to, from) {
        const missing = to.classList.contains("fb-panel-image-missing");
        for (const attr of Array.from(to.attributes)) {
            if (attr.name !== "src" && !from.hasAttribute(attr.name)) to.removeAttribute(attr.name);
        }
        for (const attr of Array.from(from.attributes)) {
            if (attr.name !== "src" && to.getAttribute(attr.name) !== attr.value) {
                to.setAttribute(attr.name, attr.value);
            }
        }
        if (missing && to.complete && !to.naturalWidth) to.classList.add("fb-panel-image-missing");
    }

    /**
     * Say what each object on the sheet IS, and which one the keyboard is on.
     *
     * Done here, after the markup, rather than inside the five functions that
     * build it. Every one of them would need the same four attributes and the
     * fifth one added next year would silently not have them -- which is how
     * the sheet came to be a page of anonymous divs in the first place. One
     * pass, and no way for an object to escape it.
     *
     * Roving tabindex: the sheet is ONE tab stop, not one per object. A figure
     * with thirty panels is not thirty stops between the canvas and the status
     * bar; it is a list, and a list is walked with the arrows.
     */
    describeObjects() {
        const objects = Array.from(this.surfaceEl.querySelectorAll(
            "[data-panel-id], [data-annotation-id]"));
        const ids = objects.map((el) => el.dataset.panelId || el.dataset.annotationId);
        // The object the keyboard was on may have been deleted, or may be on
        // another page now. The first one is a better answer than nothing,
        // because nothing means the arrows do not work until something is
        // clicked -- with a pointer.
        if (!ids.includes(this.focusId)) this.focusId = ids[0] || null;
        for (const el of objects) {
            const id = el.dataset.panelId || el.dataset.annotationId;
            el.setAttribute("role", "option");
            el.setAttribute("aria-selected", this.selection.has(id) ? "true" : "false");
            el.setAttribute("aria-label", this.objectLabel(id)
                + (this.isLocked(id) ? ", locked" : ""));
            el.tabIndex = id === this.focusId ? 0 : -1;
            // Marked here, once, for every kind of object, rather than in the
            // five functions that draw them. The class takes the object out of
            // hit-testing (see `.is-locked` in the stylesheet), so a press on
            // it lands on whatever is underneath -- usually the page, which
            // starts a marquee.
            el.classList.toggle("is-locked", this.isLocked(id));
        }
    }

    /**
     * What to call one object out loud.
     *
     * "Panel B: CD8 in tumour", not "div". A figure is a page of pictures and
     * the only thing that tells two of them apart is what is in them, so the
     * label is built from what the user themselves put on the object -- its
     * letter, its own words -- and falls back to the kind. The panel's first
     * CAPTION is those words now; the `title` it used to read is gone, and a
     * caption is what the user was writing there anyway.
     */
    objectLabel(id) {
        const panel = this.state.panel(id);
        if (panel) {
            const letter = panel.label && panel.label.visible && panel.label.text
                ? `Panel ${panel.label.text}` : "Panel";
            const caption = FigureSchema.panelCaption(panel);
            return caption ? `${letter}: ${caption}` : letter;
        }
        const annotation = this.state.document.annotations[id];
        if (!annotation) return "Object";
        if (annotation.type === "text") {
            const words = String(annotation.rich
                ? FigureRichText.plainText(annotation.rich) : "").trim();
            return words ? `Text: ${words.slice(0, 60)}` : "Text";
        }
        if (annotation.type === "shape") {
            const shape = annotation.shape && annotation.shape.preset;
            return shape ? `Shape: ${String(shape).replace(/_/g, " ")}` : "Shape";
        }
        return annotation.type.charAt(0).toUpperCase() + annotation.type.slice(1);
    }

    /** The object with this id, panel or annotation, or null. */
    objectById(id) {
        return this.state.panel(id) || this.state.document?.annotations?.[id] || null;
    }

    /** Whether the pointer may take this object. See `normalize_layer_fields`
     *  for what locked and hidden each mean. */
    isLocked(id) {
        return Boolean(this.objectById(id)?.locked);
    }

    isHidden(id) {
        return Boolean(this.objectById(id)?.hidden);
    }

    /** Neither locked nor hidden: what a drag, a nudge, an arrange or Delete
     *  may act on. Selecting from the Layers list can still hold the others. */
    isEditable(id) {
        const object = this.objectById(id);
        return Boolean(object) && !object.locked && !object.hidden;
    }

    /** Put the keyboard on one object, without scrolling the sheet under it --
     *  the arrows walk a row, and a page that jumped on every step would be a
     *  page nobody could walk. */
    focusObject(id) {
        if (!id) return;
        const el = this.surfaceEl.querySelector(
            `[data-panel-id="${FigureSchema.cssEscape(id)}"], [data-annotation-id="${FigureSchema.cssEscape(id)}"]`);
        el?.focus({ preventScroll: true });
    }

    /**
     * Whether THIS object draws its own resize handles.
     *
     * Only when it is the only thing selected. A multi-selection is sized as
     * one object -- see `previewGroupResize` -- so it gets one set of handles
     * around the lot of it, and eight more per member would be eight more ways
     * to start a gesture that means something different from what they look
     * like they mean.
     */
    showHandles(selected) {
        return Boolean(selected) && this.selection.size === 1;
    }

    /**
     * The frame a multi-selection is resized by.
     *
     * A sibling of the objects rather than a wrapper round them: they are laid
     * out absolutely on the page and re-parenting them into a box would change
     * what their coordinates are relative to. `pointer-events` is off except on
     * the handles, so the frame never takes a click meant for what is under it.
     */
    selectionUnionMarkup() {
        if (this.selection.size < 2) return "";
        const union = this.selectionUnion();
        if (!union) return "";
        return `<div class="fb-selection-union"
                     style="left:${this.toPx(union.x_mm)}px;top:${this.toPx(union.y_mm)}px;
                            width:${this.toPx(union.w_mm)}px;height:${this.toPx(union.h_mm)}px"
                >${this.handlesMarkup()}</div>`;
    }

    /**
     * The selection's size, under it, in the figure's unit -- the number a
     * figure is laid out by, where the eye already is. Not for a lone line,
     * whose box is a vector rather than a size. Hidden while a drag is in
     * flight (`.is-gesturing` on the workspace), when it would describe the
     * box the drag started from.
     */
    selectionSizeMarkup() {
        if (!this.selection.size) return "";
        const ids = Array.from(this.selection);
        if (ids.length === 1) {
            const only = this.state.document.annotations[ids[0]];
            if (only && FigureCanvas.isStrokeType(only.type)) return "";
        }
        const union = this.selectionUnion();
        if (!union) return "";
        const unit = this.unit || { per: 1, label: "mm" };
        const digits = unit.label === "in" ? 2 : 1;
        const show = (mm) => String(Number((mm / unit.per).toFixed(digits)));
        return `<span class="fb-sel-size" aria-hidden="true"
                      style="left:${this.toPx(union.x_mm + union.w_mm / 2)}px;
                             top:${this.toPx(union.y_mm + union.h_mm) + 8}px"
                >${show(union.w_mm)} × ${show(union.h_mm)} ${unit.label}</span>`;
    }

    panelMarkup(panel, index, labelStyle) {
        const place = panel.placement;
        const selected = this.selection.has(panel.panel_id);
        const label = panel.label.auto ? FigureSchema.labelFor(index, labelStyle) : panel.label.text;
        const source = this.state.source(panel.source_id);
        const status = this.state.sourceStatus[panel.source_id]?.status || "ok";

        return `<div class="fb-panel${selected ? " is-selected" : ""}"
                     data-panel-id="${FigureSchema.escapeHtml(panel.panel_id)}"
                     style="left:${this.toPx(place.x_mm)}px;top:${this.toPx(place.y_mm)}px;
                            width:${this.toPx(place.w_mm)}px;height:${this.toPx(place.h_mm)}px;
                            z-index:${place.z};${place.rotation
                                ? `transform:rotate(${place.rotation}deg);transform-origin:center;` : ""}">
            <img class="fb-panel-image" draggable="false"
                 src="${this.panelImageUrl(panel, source)}"
                 style="${FigureCanvas.flipStyle(place)}"
                 alt="">
            ${this.borderMarkup(panel)}
            ${this.scaleBarMarkup(panel, source, place)}
            ${this.colorBarMarkup(panel, place)}
            ${this.panelLabelsMarkup(panel, place, panel.label.visible && label
                ? FigureCanvas.letterRoom(panel.label, this.state.document.settings.style) : null)}
            ${panel.label.visible && label ? this.panelLetterMarkup(panel.label, label, place) : ""}
            ${status !== "ok"
                ? `<span class="fb-panel-badge fb-panel-badge-${status}"
                         title="This panel's source has ${status === "missing" ? "gone" : "changed"}">
                       <span class="fas fa-triangle-exclamation"></span></span>`
                : this.resolutionBadgeMarkup(panel)}
            ${this.isEditable(panel.panel_id) ? this.removeButtonMarkup(panel) : ""}
            ${this.showHandles(selected) ? this.handlesMarkup(true) : ""}
        </div>`;
    }

    /** The X a panel shows under the pointer: Remove from page, the same as
     *  Delete on the keyboard. Chrome, not artwork: the exporters never see it. */
    removeButtonMarkup(panel) {
        const id = FigureSchema.escapeHtml(panel.panel_id);
        return `<button type="button" class="fb-panel-remove" data-remove-panel="${id}"
                        tabindex="-1" title="Remove from page (Delete)"
                        aria-label="Remove from page">${typeof FigureIcons !== "undefined" ? FigureIcons.svg("x", 12) : "×"}</button>`;
    }

    /**
     * The panel's letter at its own anchor, size and colour, on its ground if
     * it has one -- `compose._panel_letter`'s mirror, in the panel's own
     * coordinates. It used to be a fixed 13 px in the corner whatever the zoom
     * or the figure's letter size, so the canvas and the file disagreed.
     */
    panelLetterMarkup(own, text, place) {
        const style = this.state.document.settings.style;
        const sizePt = own.size_pt || style.label_size_pt;
        const height = sizePt * FigureSchema.MM_PER_INCH / 72;
        const width = FigureCanvas.nominalWidthMm(text, sizePt);
        const pad = own.background ? 0.5 : 0;
        const at = FigureSchema.anchorBox(FigureCanvas.localPlace(place), own.position || "top_left",
                                          width + 2 * pad, height + 2 * pad, 1.2);
        const escape = FigureSchema.escapeHtml.bind(FigureSchema);
        return `<span class="fb-panel-label${own.background ? " has-ground" : ""}"
                      style="left:${this.toPx(at.x)}px;top:${this.toPx(at.y)}px;
                             padding:${this.toPx(pad)}px;font-size:${this.ptToPx(sizePt)}px;
                             line-height:${this.toPx(height)}px;color:${escape(own.color || "#ffffff")};
                             font-weight:${own.bold === false ? 400 : 700};
                             ${own.background ? `background:${escape(own.background)};` : ""}"
                >${escape(text)}</span>`;
    }

    /** A panel's border, inside its edge (`compose._panel_border`). */
    borderMarkup(panel) {
        const border = panel.border;
        if (!border || !border.visible) return "";
        return `<span class="fb-panel-border" style="border:${
            Math.max(0.5, this.ptToPx(border.width_pt || 0.75))}px solid ${
            FigureSchema.escapeHtml(border.color || "#ffffff")}"></span>`;
    }

    /**
     * The low-resolution badge, or nothing.
     *
     * A button rather than an icon, because the only useful thing about a
     * warning is what to do about it: pressing it opens the numbers and the
     * remedies (FigureWorkspace.showResolution). Drawn on the panel, which is
     * on the artwork, so it carries its own amber -- never part of the figure:
     * Preview and the exporters do not draw it.
     */
    resolutionBadgeMarkup(panel) {
        const quality = FigureCanvas.panelQuality(panel, this.state.document);
        if (!quality || !quality.low) return "";
        const id = FigureSchema.escapeHtml(panel.panel_id);
        return `<button type="button" class="fb-panel-badge fb-panel-badge-lowres"
                        data-lowres="${id}"
                        title="Low effective resolution: ${quality.ppi} ppi at this size"
                        aria-label="Low effective resolution, ${quality.ppi} ppi. Show details">
                    ${FigureIcons.svg("warn", 12)}</button>`;
    }

    /**
     * How many source pixels each printed inch of this panel holds.
     *
     * The viewport is in full-resolution image pixels by construction, so its
     * width IS what the source holds across the panel; divided by the printed
     * width in inches that is the panel's real resolution, whatever DPI the
     * file is later written at. "Low" uses the exporter's own rule -- below
     * three quarters of the figure's export DPI (`export._warnings`) -- so the
     * badge and the export dialog's warning can never disagree.
     *
     * Null for a 3-D panel, whose picture is a stored render with its own
     * size (the exporter reports that one), and for anything unplaced.
     */
    static panelQuality(panel, document_) {
        const place = panel && panel.placement;
        const view = panel && panel.scene && panel.scene.viewport;
        if (!place || !view || place.w_mm <= 0) return null;
        // `export.volume_state`'s test, mirrored.
        const volume = panel.scene.plugins?.volume?.state;
        if (volume && volume.mode === "volume") return null;
        const full = FigureSchema.frameSize(view);
        const frame = FigureSchema.frameSize(FigureSchema.shownViewport(view, place));
        if (!(frame.w > 0)) return null;
        const dpi = Number(document_?.settings?.dpi_default) || 300;
        const ppi = Math.round(frame.w / (place.w_mm / FigureSchema.MM_PER_INCH));
        return {
            ppi: ppi, dpi: dpi, low: ppi < dpi * 0.75,
            source_w: Math.round(frame.w), source_h: Math.round(frame.h),
            // Whether the panel's shape is showing less than the whole field.
            cropped: Math.round(frame.w) < Math.round(full.w)
                || Math.round(frame.h) < Math.round(full.h),
            frame_w: Math.round(full.w), frame_h: Math.round(full.h),
            // The widest the panel can print at the export DPI and still have
            // a source pixel for every printed dot.
            fit_w_mm: frame.w / dpi * FigureSchema.MM_PER_INCH,
        };
    }

    /**
     * A mirrored panel's picture, and ONLY its picture.
     *
     * The transform goes on the `<img>` rather than on the panel, because a
     * flip is about the photograph and not about the things written over it: a
     * scale bar drawn right-to-left is wrong, a reversed "50 µm" is unreadable,
     * and a panel lettered "A" that flips to a mirrored A is a figure nobody
     * can cite. The exporter draws the same line -- see `export._render_one`,
     * which mirrors the raster and then lays the furniture over it.
     */
    static flipStyle(place) {
        const parts = [];
        if (place.flip_h) parts.push("scaleX(-1)");
        if (place.flip_v) parts.push("scaleY(-1)");
        return parts.length ? `transform:${parts.join(" ")}` : "";
    }

    /** A length in points as screen pixels at the current zoom. */
    ptToPx(points) { return this.toPx(points * FigureSchema.MM_PER_INCH / 72); }

    /** A furniture size in points: the piece's own, or the figure's. */
    sizePt(own, fallback) { return own === null || own === undefined ? fallback : own; }

    /**
     * The panel's own rectangle in ITS OWN coordinates.
     *
     * Furniture is positioned inside the panel div, whose origin is the panel's
     * top-left -- so the anchor arithmetic, which `compose` runs against page
     * millimetres, runs here against a box at the origin. Same function, same
     * answers, shifted.
     */
    static localPlace(place) {
        return { x_mm: 0, y_mm: 0, w_mm: place.w_mm, h_mm: place.h_mm };
    }

    /**
     * A scale bar, or nothing at all.
     *
     * Two kinds, and the difference is what the picture can support. A PHYSICAL
     * bar needs the source's calibration and draws nothing without it -- never a
     * bar from an assumed pixel size, which is wrong and looks exactly like one
     * that is right. A PIXEL bar (`unit === "px"`) needs no calibration at all,
     * because the viewport is in image pixels by construction, and "500 px" is a
     * true statement about an uncalibrated import instead of silence.
     *
     * The block is the caption and the rule together, anchored as one, which
     * is what `compose._scalebar_instructions` does -- so a bar moved to the
     * top-left corner keeps its caption above it in both renderers instead of
     * one of them hanging it off the edge of the panel.
     */
    scaleBarMarkup(panel, source, place) {
        const bar = panel.scalebar;
        if (!bar.visible) return "";
        // Measured across the part of the frame the panel shows, which is the
        // whole frame unless the panel's shape crops it.
        const measure = FigureCanvas.scaleBarLength(
            bar, source, FigureSchema.shownViewport(panel.scene.viewport, place));
        if (!measure) return "";
        const fraction = measure.fraction;

        const style = this.state.document.settings.style;
        const sizePt = this.sizePt(bar.label_size_pt, style.font_size_pt);
        const caption = measure.caption;
        const labelled = bar.label !== false && Boolean(caption);
        const captionMm = labelled ? sizePt * FigureSchema.MM_PER_INCH / 72 + 0.4 : 0;
        const widthMm = fraction * place.w_mm;
        const at = FigureSchema.anchorBox(FigureCanvas.localPlace(place), bar.position,
            widthMm, captionMm + bar.thickness_mm, bar.margin_mm);
        const align = FigureSchema.anchorParts(bar.position).column;

        return `<span class="fb-panel-scalebar"
                      style="left:${this.toPx(at.x)}px;top:${this.toPx(at.y)}px;
                             width:${this.toPx(widthMm)}px">
            ${labelled ? `<span class="fb-panel-scalebar-label"
                  style="font-size:${this.ptToPx(sizePt)}px;text-align:${align};
                         justify-content:${align === "right" ? "flex-end" : (align === "center" ? "center" : "flex-start")};
                         height:${this.toPx(captionMm - 0.4)}px;
                         margin-bottom:${this.toPx(0.4)}px;
                         color:${FigureSchema.escapeHtml(bar.color)}"
                >${FigureSchema.escapeHtml(caption)}</span>` : ""}
            <span class="fb-panel-scalebar-rule"
                  style="height:${this.toPx(bar.thickness_mm)}px;
                         background:${FigureSchema.escapeHtml(bar.color)}"></span>
        </span>`;
    }

    /**
     * How long a bar is as a fraction of the panel, and what its caption reads.
     *
     * Pure and static so the sidebar can ask the same question the canvas draws
     * from -- "what length is this bar actually going to be?" is the number the
     * Length field shows when it is left on automatic, and two answers to it
     * would be a field that disagrees with the picture beside it.
     *
     * `compose.scale_bar`'s mirror. A bar is measured in PIXELS when the panel
     * asked for that, and also whenever there is no calibration to measure it
     * any other way -- the viewport is in image pixels by construction, so "500
     * px" is always available and always true. Only the physical bar can come
     * back null, and then only because it would not fit.
     */
    static scaleBarLength(bar, source, viewport) {
        // Across the PANEL, which on a turned capture is the frame's width
        // rather than the width of the image box around it.
        const spanPx = viewport && FigureSchema.frameSize(viewport).w;
        if (!(spanPx > 0)) return null;
        const spanUm = FigureSchema.physicalWidthUm(source, viewport);
        if (bar.unit === "px" || !spanUm) {
            const length = bar.target_px || FigureSchema.scaleBarLength(spanPx);
            if (!(length > 0) || length > spanPx) return null;
            return { fraction: length / spanPx, length: length,
                     caption: FigureSchema.formatPixels(length) };
        }
        const length = bar.target_um || FigureSchema.scaleBarLength(spanUm);
        if (!(length > 0) || length > spanUm) return null;
        return { fraction: length / spanUm, length: length,
                 caption: FigureSchema.formatMicrons(length, bar.unit) };
    }

    /**
     * An intensity ramp per visible channel, with ticks in raw units.
     *
     * One bar per channel and not one shared axis, because each channel has its
     * own display window: a single axis would have to print one channel's
     * numbers under all of them, which is a colour bar that is wrong for every
     * channel but one.
     *
     * The arithmetic is `compose._colorbar_instructions`', lane for lane, so
     * what is on screen is what the PDF gets.
     */
    colorBarMarkup(panel, place) {
        const bar = panel.colorbar;
        if (!bar || !bar.visible) return "";
        const rows = FigureCanvas.colorBarRows(panel);
        if (!rows.length) return "";

        const style = this.state.document.settings.style;
        const sizePt = this.sizePt(bar.label_size_pt, style.font_size_pt);
        const labelMm = sizePt * FigureSchema.MM_PER_INCH / 72;
        const ticked = bar.ticks > 0;
        const tickMm = ticked ? bar.tick_length_mm : 0;
        const vertical = bar.orientation === "vertical";

        let laneMm;
        let blockW;
        let blockH;
        const lengthMm = (vertical ? place.h_mm : place.w_mm) / 3;
        if (vertical) {
            const widest = Math.max(...rows.map((row) =>
                FigureCanvas.nominalWidthMm(row.labels[row.labels.length - 1], sizePt)));
            laneMm = bar.thickness_mm + (ticked ? tickMm + widest : 0);
            blockW = laneMm * rows.length + bar.gap_mm * (rows.length - 1);
            blockH = lengthMm;
        } else {
            laneMm = bar.thickness_mm + tickMm + (ticked ? labelMm : 0);
            blockW = lengthMm;
            blockH = laneMm * rows.length + bar.gap_mm * (rows.length - 1);
        }

        // compose._colorbar_instructions' rule: the end labels overhang the
        // bar, and the block is anchored with that overhang so a bar in a
        // corner keeps its labels inside the panel.
        let overA = 0;
        let overB = 0;
        if (ticked && vertical) {
            overA = overB = labelMm / 2;
        } else if (ticked) {
            overA = Math.max(...rows.map((row) => FigureCanvas.nominalWidthMm(row.labels[0], sizePt))) * 0.6;
            overB = Math.max(...rows.map((row) => FigureCanvas.nominalWidthMm(row.labels[row.labels.length - 1], sizePt))) * 0.6;
        }
        const at = vertical
            ? FigureSchema.anchorBox(FigureCanvas.localPlace(place), bar.position,
                blockW, blockH + overA + overB, bar.margin_mm)
            : FigureSchema.anchorBox(FigureCanvas.localPlace(place), bar.position,
                blockW + overA + overB, blockH, bar.margin_mm);
        if (vertical) at.y += overA;
        else at.x += overA;
        const lanes = rows.map((row, index) => (vertical
            ? this.colorBarLaneVertical(row, index * (laneMm + bar.gap_mm), lengthMm,
                bar, sizePt, tickMm)
            : this.colorBarLaneHorizontal(row, index * (laneMm + bar.gap_mm), lengthMm,
                bar, sizePt, tickMm))).join("");

        return `<span class="fb-panel-colorbar"
                      style="left:${this.toPx(at.x)}px;top:${this.toPx(at.y)}px;
                             width:${this.toPx(blockW)}px;height:${this.toPx(blockH)}px"
                >${lanes}</span>`;
    }

    colorBarLaneHorizontal(row, offsetMm, lengthMm, bar, sizePt, tickMm) {
        const ticks = FigureCanvas.tickPositions(bar.ticks).map((position, index) => `
            <span class="fb-colorbar-tick"
                  style="left:${(position * 100).toFixed(3)}%;
                         top:${this.toPx(bar.thickness_mm)}px;
                         height:${this.toPx(tickMm)}px;
                         width:${Math.max(1, this.ptToPx(bar.tick_width_pt))}px;
                         background:${FigureSchema.escapeHtml(bar.tick_color)}"></span>
            <span class="fb-colorbar-tick-label"
                  style="left:${(position * 100).toFixed(3)}%;
                         top:${this.toPx(bar.thickness_mm + tickMm)}px;
                         font-size:${this.ptToPx(sizePt)}px;
                         transform:translateX(-50%);
                         color:${FigureSchema.escapeHtml(bar.tick_color)}"
            >${FigureSchema.escapeHtml(row.labels[index])}</span>`).join("");
        return `<span class="fb-colorbar-lane"
                      style="left:0;top:${this.toPx(offsetMm)}px;
                             width:${this.toPx(lengthMm)}px">
            <span class="fb-colorbar-ramp"
                  style="height:${this.toPx(bar.thickness_mm)}px;
                         background:linear-gradient(to right,${row.ramp.join(",")})"></span>
            ${bar.ticks > 0 ? ticks : ""}
        </span>`;
    }

    colorBarLaneVertical(row, offsetMm, lengthMm, bar, sizePt, tickMm) {
        const ticks = FigureCanvas.tickPositions(bar.ticks).map((position, index) => `
            <span class="fb-colorbar-tick"
                  style="top:${((1 - position) * 100).toFixed(3)}%;
                         left:${this.toPx(bar.thickness_mm)}px;
                         width:${this.toPx(tickMm)}px;
                         height:${Math.max(1, this.ptToPx(bar.tick_width_pt))}px;
                         background:${FigureSchema.escapeHtml(bar.tick_color)}"></span>
            <span class="fb-colorbar-tick-label"
                  style="top:${((1 - position) * 100).toFixed(3)}%;
                         left:${this.toPx(bar.thickness_mm + tickMm)}px;
                         font-size:${this.ptToPx(sizePt)}px;
                         transform:translateY(-50%);
                         color:${FigureSchema.escapeHtml(bar.tick_color)}"
            >${FigureSchema.escapeHtml(row.labels[index])}</span>`).join("");
        // Low intensity at the BOTTOM, which is how a reader expects a vertical
        // scale to run -- `to top` rather than reversing the stop list, which is
        // what the exporter has to do because a PDF ramp is a run of rectangles.
        return `<span class="fb-colorbar-lane"
                      style="top:0;left:${this.toPx(offsetMm)}px;
                             height:${this.toPx(lengthMm)}px">
            <span class="fb-colorbar-ramp"
                  style="width:${this.toPx(bar.thickness_mm)}px;height:100%;
                         background:linear-gradient(to top,${row.ramp.join(",")})"></span>
            ${bar.ticks > 0 ? ticks : ""}
        </span>`;
    }

    /**
     * One ramp and its tick labels per visible channel, low end first.
     *
     * Pure and static so the probe can check it without a document.
     * `compose.colorbar_rows`.
     */
    static colorBarRows(panel) {
        const positions = FigureCanvas.tickPositions(panel.colorbar.ticks);
        return (panel.scene.channels || [])
            .filter((channel) => channel.visible !== false)
            .map((channel) => {
                const [low, high] = channel.window || [0, 65535];
                return {
                    label: channel.fullname_at_capture || channel.key,
                    ramp: FigureSchema.channelRamp(channel.color),
                    labels: positions.map((position) =>
                        FigureSchema.formatIntensity(low + (high - low) * position)),
                };
            });
    }

    /** Where the ticks fall along a bar, from its low end. `compose`'s. */
    static tickPositions(count) {
        if (count <= 1) return [0];
        return Array.from({ length: count }, (unused, index) => index / (count - 1));
    }

    /** Roughly how wide a string is. `compose.NOMINAL_CHAR_EM`, and used for the
     *  same one purpose: deciding how much room a block claims. */
    static nominalWidthMm(text, sizePt) {
        return String(text).length * 0.55 * sizePt * FigureSchema.MM_PER_INCH / 72;
    }

    /**
     * The free captions a user has put on this panel.
     *
     * Two sent to the same corner STACK, one line apart, in storage order. They
     * used to sit exactly on top of each other on the theory that a visible
     * collision beats a silent offset -- which held while captions were typed
     * one at a time, and stopped holding the moment one gesture could add a
     * caption per channel.
     *
     * Bottom anchors stack UPWARD, so a lone caption sits exactly where it
     * always did and the block grows into the panel rather than off its edge.
     * `compose._panel_label_instructions` is the mirror, gap for gap.
     */
    panelLabelsMarkup(panel, place, reserved = null) {
        const entries = panel.labels || [];
        if (!entries.length) return "";
        const style = this.state.document.settings.style;
        const local = FigureCanvas.localPlace(place);
        const used = new Map(Object.entries(reserved || {}));
        return entries.filter((entry) => entry.text).map((entry) => {
            const sizePt = this.sizePt(entry.size_pt, style.label_size_pt);
            const heightMm = sizePt * FigureSchema.MM_PER_INCH / 72;
            const widthMm = place.w_mm - 2.4;
            const at = FigureSchema.anchorBox(local, entry.position, widthMm, heightMm, 1.2);
            const taken = used.get(entry.position) || 0;
            const top = at.y + (FigureSchema.anchorParts(entry.position).row === "bottom"
                ? -taken : taken);
            used.set(entry.position, taken + heightMm + FigureCanvas.LABEL_GAP_MM);
            return `<span class="fb-panel-caption"
                          style="left:${this.toPx(at.x)}px;top:${this.toPx(top)}px;
                                 width:${this.toPx(widthMm)}px;
                                 font-size:${this.ptToPx(sizePt)}px;
                                 text-align:${FigureSchema.anchorParts(entry.position).column};
                                 font-weight:${entry.bold ? 700 : 400};
                                 font-style:${entry.italic ? "italic" : "normal"};
                                 color:${FigureSchema.escapeHtml(entry.color)}"
                    >${FigureSchema.escapeHtml(entry.text)}</span>`;
        }).join("");
    }

    /**
     * {corner: mm} the panel's letter takes from the captions sent to its
     * corner: they start below it (above it at the bottom), so channel labels
     * added to the default top-left corner no longer write through the "A".
     * `compose.letter_room` is the mirror.
     */
    static letterRoom(own, style) {
        const sizePt = own.size_pt || style.label_size_pt;
        const pad = own.background ? 0.5 : 0;
        const height = sizePt * FigureSchema.MM_PER_INCH / 72 + 2 * pad;
        return { [own.position || "top_left"]: height + FigureCanvas.LABEL_GAP_MM };
    }

    /** Between two captions sent to the same corner, in millimetres.
     *  `compose.PANEL_LABEL_GAP_MM`. */
    static get LABEL_GAP_MM() { return 0.4; }

    /**
     * Where a panel's picture comes from on screen.
     *
     * An imported asset is served straight from the figure's own directory:
     * there is nothing to preview because the file IS the panel, and rendering
     * a preview of it would be storing a worse copy of something already here.
     * Everything else is the cached capture raster -- unless something is
     * currently showing this panel unsaved, in which case its override wins.
     * See `previewOverrides`.
     */
    panelImageUrl(panel, source) {
        const override = this.previewOverrides.get(panel.panel_id);
        if (override) return override;
        if (source && source.kind === "imported_asset" && source.asset_id) {
            return this.api.assetUrl(this.figureId, source.asset_id);
        }
        return this.api.previewUrl(this.figureId, panel.panel_id, panel.render_revision);
    }

    handlesMarkup(rotatable) {
        const handles = ["nw", "ne", "se", "sw", "n", "e", "s", "w"].map((handle) =>
            `<span class="fb-handle fb-handle-${handle}" data-handle="${handle}"></span>`).join("");
        if (!rotatable) return handles;

        // A square of dead space just OUTSIDE each corner, which rotates.
        //
        // The handle above the top edge is the one that ADVERTISES rotation --
        // it is visible, so it is how anybody finds out the object turns at
        // all -- and these are how it is actually done once you know: the
        // corner is where the pointer already is at the end of a resize, and
        // reaching up to a single handle to turn something is a detour every
        // other tool stopped asking for years ago.
        //
        // Drawn FIRST and given a lower z-index than the handles, so the four
        // pixels where a zone laps over the resize handle sharing its corner
        // still resize. They carry `fb-handle` because that is the class
        // `pointerDown` looks for; everything that makes a handle look like a
        // handle is turned off again in the stylesheet.
        const zones = ["nw", "ne", "se", "sw"].map((corner) =>
            `<span class="fb-handle fb-rotate-zone fb-rotate-${corner}"
                   data-handle="rotate"></span>`).join("");
        return zones + handles
            + '<span class="fb-handle fb-handle-rotate" data-handle="rotate"></span>';
    }

    /** Points per millimetre. Annotation stroke and font sizes are stored in
     *  points because that is what the PDF exporter draws in. */
    static get PT_PER_MM() { return 2.8346; }

    annotationMarkup(annotation) {
        if (FigureCanvas.isStrokeType(annotation.type)) {
            return this.strokeMarkup(annotation);
        }
        const geometry = annotation.geometry;
        const selected = this.selection.has(annotation.annotation_id) ? " is-selected" : "";
        // A rotation turns the whole box about its own centre, AFTER the layout
        // inside it is settled -- the same rule the PDF and raster writers use.
        // CSS carries hit-testing through a transform, so `closest()` keeps
        // working and only `resizedBox` has to know the angle.
        const rotation = geometry.rotation
            ? `transform:rotate(${geometry.rotation}deg);transform-origin:center;` : "";
        const style = [
            `left:${this.toPx(geometry.x_mm)}px`,
            `top:${this.toPx(geometry.y_mm)}px`,
            `width:${this.toPx(geometry.w_mm)}px`,
            `height:${this.toPx(geometry.h_mm)}px`,
            `z-index:${FigureSchema.stackIndex(this.state.document, "annotation", annotation.z)}`,
            // Escaped although the server checks colours: this string is an
            // attribute value, and a quote in it would end the attribute.
            `color:${FigureSchema.escapeHtml(annotation.style.color)}`,
        ].join(";");

        if (annotation.type === "text") {
            return `<div class="fb-annotation fb-annotation-text${selected}"
                        style="${style};${rotation}"
                        data-annotation-id="${FigureSchema.escapeHtml(annotation.annotation_id)}"
                    >${this.textMarkup(annotation)}${
                        this.showHandles(selected) ? this.handlesMarkup(true) : ""}</div>`;
        }
        if (annotation.type === "shape") {
            const opacity = annotation.style.opacity === undefined ? 1 : annotation.style.opacity;
            return `<div class="fb-annotation fb-annotation-shape${selected}"
                        style="${style};${rotation}opacity:${opacity}"
                        data-annotation-id="${FigureSchema.escapeHtml(annotation.annotation_id)}"
                    >${this.shapeMarkup(annotation)}${this.shapeFurniture(annotation, selected)}</div>`;
        }
        const fill = annotation.style.fill
            ? `background:${FigureSchema.escapeHtml(annotation.style.fill)};` : "";
        return `<div class="fb-annotation fb-annotation-${FigureSchema.escapeHtml(annotation.type)}${selected}"
                     style="${style};${rotation}${fill}border-color:${FigureSchema.escapeHtml(annotation.style.color)};
                            border-width:${Math.max(1,
                                annotation.style.line_width_pt * this.scale / FigureCanvas.PT_PER_MM)}px"
                     data-annotation-id="${FigureSchema.escapeHtml(annotation.annotation_id)}"
                >${this.showHandles(selected) ? this.handlesMarkup(true) : ""}</div>`;
    }

    // -- shapes ------------------------------------------------------------

    /**
     * A shape's own svg: the path in its box, and a fat transparent twin under
     * it to take the clicks.
     *
     * `viewBox="0 0 1 1"` with `preserveAspectRatio="none"` is what makes a
     * resize free. The div IS the box, the browser scales the path into it, and
     * a drag rewrites four CSS lengths rather than every coordinate -- which is
     * also why `previewBox` needs no shape case at all. The price is that the
     * scaling is non-uniform, so `vector-effect="non-scaling-stroke"` is not
     * decoration: without it a 2pt outline on a shape stretched to twice its
     * width is 4pt down one side and 2pt down the other. It is also what keeps
     * a 2px border 2px after a resize, which is what anyone expects and what
     * the export does.
     *
     * The hit path is the line/arrow argument applied to a closed shape. An
     * UNFILLED shape answers on its ink only -- a filled hit area over an
     * outline drawn round a panel would be a place where clicking the panel
     * quietly stopped working -- and a filled one answers anywhere inside it,
     * because that is where its ink is.
     */
    shapeMarkup(annotation) {
        const shape = annotation.shape;
        if (!shape || !shape.nodes || shape.nodes.length < 2) return "";
        const d = FigureShapeGeometry.pathD(shape.nodes, shape.closed);
        const stroke = annotation.style.line_width_pt > 0
            ? Math.max(1, annotation.style.line_width_pt * this.scale / FigureCanvas.PT_PER_MM)
            : 0;
        // Only a closed path is filled, and the stored colour is left alone --
        // reclosing the path brings it back. `compose` makes the same decision
        // for the exporters; neither reads it off the other.
        const filled = Boolean(shape.closed && annotation.style.fill);
        const hit = Math.max(FigureCanvas.SHAPE_HIT_PX, stroke);
        // The inside of a closed OUTLINE is grabbable as well (.fb-shape-body),
        // the way Figma and Keynote treat one. It never takes a press meant for
        // what shows through it: `pointerDown` hands such a press to the object
        // underneath (`objectBelow`) unless this shape is already selected, so
        // a box drawn round a panel still lets the panel be clicked.
        const body = shape.closed && !filled
            ? `<path class="fb-shape-body" d="${d}" pointer-events="fill"/>` : "";
        return `<svg class="fb-shape" viewBox="0 0 1 1" preserveAspectRatio="none">`
            + body
            + `<path class="fb-shape-hit" d="${d}" stroke-width="${hit}"`
            + ` pointer-events="${filled ? "all" : "stroke"}"`
            + ` vector-effect="non-scaling-stroke"/>`
            + `<path d="${d}" fill="${filled ? FigureSchema.escapeHtml(annotation.style.fill) : "none"}"`
            + ` stroke="${stroke ? FigureSchema.escapeHtml(annotation.style.color) : "none"}"`
            + ` stroke-width="${stroke}" stroke-linejoin="round" stroke-linecap="round"`
            + ` vector-effect="non-scaling-stroke"/></svg>`;
    }

    /** What sits on top of a selected shape: resize handles normally, and the
     *  node editor's own furniture while it has this shape open. The two are
     *  exclusive on purpose -- transform handles and node handles a few pixels
     *  apart is the ambiguity Edit Points exists to remove. */
    shapeFurniture(annotation, selected) {
        if (this.pointEditor && this.pointEditor.annotationId === annotation.annotation_id) {
            return this.pointEditor.markup(annotation);
        }
        return this.showHandles(selected) ? this.handlesMarkup(true) : "";
    }

    /** The preset a `shape:<id>` tool names, or null for every other tool --
     *  including the custom drawing modes, which have no geometry until the
     *  user has drawn some. */
    static shapePreset(tool) {
        if (typeof tool !== "string" || !tool.startsWith("shape:")) return null;
        return FigureShapeDefs.byId(tool.slice(6));
    }

    /** The custom drawing mode a `shape:<id>` tool names, or null. The two
     *  helpers partition the same namespace: a `shape:` tool is a preset if the
     *  definitions know the id and a drawing mode if they do not. */
    static shapeMode(tool) {
        if (typeof tool !== "string" || !tool.startsWith("shape:")) return null;
        return FigureShapeDefs.byId(tool.slice(6)) ? null : tool.slice(6);
    }

    /**
     * The style overlay a line tool carries, or null if this is not one.
     *
     * The same shape of answer as `shapePreset` above, and the same grammar:
     * the card arms `line:<variant>` and this is what turns that back into the
     * handful of style keys the variant means. The bare names `"line"` and
     * `"arrow"` still work -- they are what the rail's old menu armed, they are
     * what the annotation types are called, and `"arrow"` has to keep placing
     * the open-headed line it always placed.
     *
     * An empty object is a real answer (a plain line) and is not null, so
     * callers must test against null rather than for truthiness.
     */
    static lineTool(tool) {
        if (typeof tool !== "string") return null;
        if (tool === "line") return { line_style: "solid" };
        if (tool === "arrow") return { line_style: "solid", end_head: "open" };
        if (!tool.startsWith("line:")) return null;
        const variant = FigureLineDefs.byId(tool.slice(5));
        return variant ? { ...variant.style } : null;
    }

    /**
     * The text style a text tool carries, or null if this is not one.
     *
     * The third of the same family as `shapePreset` and `lineTool`, and the
     * same grammar: the card arms `text:<id>` and this turns that back into the
     * size and the marks the id means. The bare name `"text"` still works and
     * answers the body style -- it is what the rail armed before the card
     * existed, and what the body row inserts is exactly the box it placed.
     *
     * What comes back is never used as an annotation FIELD. A text box does not
     * remember which row of the card made it; the size lands on the box's own
     * style and the marks on the words as they are typed, and after that it is
     * an ordinary text box.
     */
    static textTool(tool) {
        if (typeof tool !== "string") return null;
        if (tool === "text") return FigureRichText.preset("body");
        if (!tool.startsWith("text:")) return null;
        return FigureRichText.preset(tool.slice(5));
    }

    /** A node list nothing else holds a reference into. */
    static copyNodes(nodes) {
        return nodes.map((node) => ({
            x: node.x, y: node.y, type: node.type,
            in: node.in ? { x: node.in.x, y: node.in.y } : null,
            out: node.out ? { x: node.out.x, y: node.out.y } : null,
        }));
    }

    // -- text ------------------------------------------------------------

    /**
     * Every line of a text annotation, positioned. Pure arithmetic, no DOM.
     *
     * The JavaScript half of `compose._text_layout`, and
     * `test_the_canvas_and_the_exporter_put_the_baseline_in_the_same_place`
     * asserts the two agree to a nanometre. If they drift, the caption sits in
     * one place on screen and another in the PDF -- and nothing says so until
     * somebody opens the export.
     *
     * Where the lines BREAK is not decided here. Only a browser can measure a
     * string, so the browser breaks them once (`FigureRichText.rewrap`) and the
     * break is stored; this only stacks lines that already exist.
     *
     * Baselines come back in millimetres from the PAGE top, matching the
     * exporter. `textMarkup` subtracts the box's own origin.
     */
    static textLayout(annotation) {
        const style = annotation.style;
        const geometry = annotation.geometry;
        // Falls back to normalising the flat string, because the draft this
        // draws from is OPTIMISTIC: `state.commit` applies the change locally
        // and the server's normaliser -- which is what puts `rich` on an
        // annotation -- has not run yet. Without this a text box drawn a moment
        // ago renders as nothing at all until the page is reloaded.
        const rich = annotation.rich && annotation.rich.lines
            ? annotation.rich
            : FigureRichText.normalize(annotation.text || "", null);
        const lines = rich.lines;

        const measured = lines.map((line) => {
            const metrics = FigureRichText.lineMetrics(line.runs, style);
            return { runs: line.runs, hard: line.hard !== false, ...metrics };
        });
        const block = measured.reduce((total, line) => total + line.lead, 0);

        let top = geometry.y_mm;
        if (style.valign === "middle") top += (geometry.h_mm - block) / 2;
        else if (style.valign === "bottom") top += geometry.h_mm - block;

        let cursor = top;
        const out = measured.map((line, index) => {
            // The line sits centred in its own box, half the leading above and
            // half below, so a line mixing an 8 pt caption with a 6 pt
            // superscript lands where a reader expects rather than riding the
            // bottom of the box.
            const halfLead = (line.lead - (line.ascent + line.descent)) / 2;
            const next = measured[index + 1];
            const entry = {
                baseline_mm: cursor + halfLead + line.ascent,
                lead_mm: line.lead,
                runs: line.runs,
                last_of_paragraph: !next || next.hard,
            };
            cursor += line.lead;
            return entry;
        });
        return { block_h_mm: block, lines: out };
    }

    /**
     * A text annotation's words, as SVG inside its box.
     *
     * SVG rather than a styled <div> because `<text y>` places the BASELINE
     * exactly at y. A div's baseline comes from whatever font file the browser
     * actually resolved -- Arial where the PDF holds Helvetica -- and those
     * differ by about 0.09 em, which at 8 pt is a quarter of a millimetre of
     * disagreement that no test could reach. Putting the baseline in the markup
     * takes the browser's guess out of the loop entirely.
     *
     * Each run is its own <text> at a computed pen position, which is the same
     * walk both exporters do, so a line of mixed styling cannot be spaced one
     * way here and another way there. The precedent is `strokeMarkup`, which
     * already draws lines and arrows as inline SVG.
     */
    textMarkup(annotation) {
        const layout = FigureCanvas.textLayout(annotation);
        const style = annotation.style;
        const boxWidth = this.toPx(annotation.geometry.w_mm);
        const parts = [];

        for (const line of layout.lines) {
            if (!line.runs.length) continue;
            const runs = line.runs.map((run) => FigureRichText.resolveRun(run, style));
            const widths = runs.map((run) => this.measureRun(run));
            let lineWidth = widths.reduce((total, width) => total + width, 0);
            // Trailing whitespace is excluded from the width so a wrapped line
            // centres on its words. The space the break landed on is kept in
            // the run -- that is what makes the break reversible -- and would
            // otherwise pull every centred line slightly left.
            const last = runs[runs.length - 1];
            if (last.text !== last.text.replace(/\s+$/, "")) {
                lineWidth -= widths[widths.length - 1]
                    - this.measureRun({ ...last, text: last.text.replace(/\s+$/, "") });
            }

            let pen = 0;
            if (style.align === "center") pen = (boxWidth - lineWidth) / 2;
            else if (style.align === "right") pen = boxWidth - lineWidth;
            let extra = 0;
            if (style.align === "justify" && !line.last_of_paragraph) {
                const gaps = runs.reduce(
                    (total, run) => total + (run.text.split(" ").length - 1), 0);
                if (gaps && boxWidth > lineWidth) extra = (boxWidth - lineWidth) / gaps;
            }

            const baseline = this.toPx(line.baseline_mm - annotation.geometry.y_mm);
            for (let index = 0; index < runs.length; index += 1) {
                const run = runs[index];
                const spread = extra * (run.text.split(" ").length - 1);
                const width = widths[index] + spread;
                parts.push(this.runMarkup(run, pen, baseline, extra));
                parts.push(this.decorationMarkup(run, pen, baseline, width));
                pen += width;
            }
        }
        // overflow visible: a box narrower than a word shows the word running
        // past its edge rather than clipping it, which is the honest picture --
        // the export will do the same.
        return `<svg class="fb-text-svg" width="100%" height="100%" overflow="visible"
                     aria-hidden="true">${parts.join("")}</svg>`;
    }

    runMarkup(run, x, baseline, wordSpacing) {
        const escape = FigureSchema.escapeHtml.bind(FigureSchema);
        return `<text x="${x}" y="${baseline}" xml:space="preserve"
                      font-family='${escape(FigureRichText.cssStack(run.family))}'
                      font-size="${this.fontPx(run.size_pt)}"
                      ${run.bold ? 'font-weight="bold"' : ""}
                      ${run.italic ? 'font-style="italic"' : ""}
                      ${wordSpacing ? `word-spacing="${wordSpacing}"` : ""}
                      fill="${escape(run.color)}">${escape(run.text)}</text>`;
    }

    /**
     * Underline and strike, as drawn rules.
     *
     * Not `text-decoration`: SVG takes the underline's position from the font
     * file the browser resolved, and the PDF has no underline of its own at all
     * -- it is always a drawn rule. Both sides use the same fraction of the em
     * instead, so the mark lands in the same place in both.
     */
    decorationMarkup(run, x, baseline, width) {
        const em = this.fontPx(run.size_pt);
        const thickness = Math.max(1, em * FigureRichText.UNDERLINE_THICKNESS_EM);
        const rules = [];
        if (run.underline) rules.push(baseline + em * FigureRichText.UNDERLINE_OFFSET_EM);
        if (run.strike) rules.push(baseline - em * FigureRichText.STRIKE_OFFSET_EM);
        return rules.map((y) =>
            `<rect x="${x}" y="${y}" width="${Math.max(0, width)}" height="${thickness}"
                   fill="${FigureSchema.escapeHtml(run.color)}"></rect>`).join("");
    }

    /** A run's type size in CSS pixels at the current zoom. */
    fontPx(sizePt) {
        return sizePt * FigureRichText.MM_PER_PT * this.scale;
    }

    /**
     * How wide a run is, in CSS pixels.
     *
     * The one genuinely browser-bound piece of text layout, which is why
     * `FigureRichText.rewrap` takes a measuring function rather than calling
     * this: node has no text engine, and a probe that could not measure could
     * not test the breaking algorithm at all.
     *
     * Returns 0 without a real canvas, which is the probe's case -- a fake
     * measurement would be worse than none, because it would look like layout.
     */
    measureRun(run) {
        if (!this._measureCtx) {
            const canvas = document.createElement("canvas");
            this._measureCtx = canvas.getContext ? canvas.getContext("2d") : null;
        }
        if (!this._measureCtx) return 0;
        this._measureCtx.font = `${run.italic ? "italic " : ""}${run.bold ? "bold " : ""}`
            + `${this.fontPx(run.size_pt)}px ${FigureRichText.cssStack(run.family)}`;
        return this._measureCtx.measureText(run.text).width;
    }

    /** Re-break a text annotation to its own box width, in millimetres. */
    rewrapAnnotation(annotation) {
        return FigureRichText.rewrap(
            annotation.rich, annotation.geometry.w_mm, annotation.style,
            (text, run) => this.toMm(this.measureRun({ ...run, text: text })));
    }

    /** Whether an annotation is drawn as a stroke rather than as a box.
     *
     *  `arrow` is `line` with a head on it and nothing else: one renderer, one
     *  set of tools, one panel. The two types stay distinct in the DOCUMENT
     *  only because every figure drawn before this is full of `arrow`, and
     *  dropping a type from `ANNOTATION_TYPES` deletes every annotation of it
     *  on the next read. New ones are always `line`. */
    static isStrokeType(type) { return type === "line" || type === "arrow"; }

    /**
     * A line or an arrow, as real SVG.
     *
     * These used to render as empty bordered boxes -- the schema, the
     * operations and the PDF exporter all understood them and the canvas drew a
     * rectangle, so an arrow looked like a rectangle right up until it was
     * exported.
     *
     * Three things make this fiddlier than the other four types:
     *
     * **The geometry is a vector, not a box.** `w_mm` and `h_mm` are legally
     * negative -- they are the offset from the start point to the end point --
     * and a div cannot have a negative width. The element is therefore the
     * NORMALISED bounds, padded, with the line drawn inside it in local
     * coordinates. `x1,y1` is always the start and `x2,y2` always the end,
     * whichever way round the box came out.
     *
     * **A diagonal's bounding box is mostly empty.** A long arrow across a page
     * has a bounding box covering a quarter of it, and a box that took clicks
     * would be a place where selecting panels underneath quietly stopped
     * working. So the container takes no pointer events and a fat transparent
     * line under the visible one does, which is the standard trick and the only
     * one that puts the hit area on the ink.
     *
     * **The ink is not always a stroke.** A taper has no constant width, so it
     * is a filled polygon; a solid head is filled too. Every one of those
     * shapes comes out of `FigureStrokeGeometry`, which is also what `compose`
     * feeds the exporters -- the canvas and the PDF cannot disagree about where
     * a barb goes, because neither of them knows.
     */
    strokeMarkup(annotation) {
        const geometry = annotation.geometry;
        const own = annotation.style;
        const selected = this.selection.has(annotation.annotation_id);
        const width = this.toPx(geometry.w_mm);
        const height = this.toPx(geometry.h_mm);
        // Points to screen pixels. Stroke widths and head sizes are stored in
        // points because that is what the PDF draws in, and the conversion has
        // to happen here rather than in the geometry so that the SAME numbers
        // reach the exporter in millimetres.
        const perPt = this.scale / FigureCanvas.PT_PER_MM;
        const stroke = Math.max(1, own.line_width_pt * perPt);
        const size = FigureStrokeGeometry.headSize(
            own.head_size_pt, own.line_width_pt) * perPt;
        const heads = [
            FigureStrokeGeometry.headGeometry(own.start_head, size, stroke),
            FigureStrokeGeometry.headGeometry(own.end_head, size, stroke),
        ];
        const pad = Math.max(heads[0].extent, heads[1].extent) + stroke + 2;

        const x1 = pad + (width < 0 ? -width : 0);
        const y1 = pad + (height < 0 ? -height : 0);
        const x2 = pad + (width < 0 ? 0 : width);
        const y2 = pad + (height < 0 ? 0 : height);
        const p1 = [x1, y1];
        const p2 = [x2, y2];

        const color = FigureSchema.escapeHtml(own.color);
        const opacity = own.opacity;
        const n = (value) => Math.round(value * 1000) / 1000;
        const points = (list) => list.map(([px, py]) => `${n(px)},${n(py)}`).join(" ");
        const parts = [];

        // The hit line is the full untrimmed span and sized from the ink rather
        // than from the CSS, which carries a 12px literal that a fat pen would
        // otherwise stick out of.
        parts.push(`<line class="fb-stroke-hit" x1="${n(x1)}" y1="${n(y1)}"`
            + ` x2="${n(x2)}" y2="${n(y2)}"`
            + ` stroke-width="${n(Math.max(12, stroke + 8))}"/>`);

        const [shaftStart, shaftEnd] = FigureStrokeGeometry.trimmedShaft(
            p1, p2, heads[0].trim, heads[1].trim);
        if (FigureStrokeGeometry.isTaper(own.edge)) {
            // A taper is ink, not a pen, so `line_style` has nothing to dash --
            // stored and deliberately not drawn. See `strokegeom.taper_outline`.
            const ribbon = FigureStrokeGeometry.taperOutline(
                p1, p2, stroke, own.edge, heads[0].trim, heads[1].trim);
            parts.push(`<polygon points="${points(ribbon)}" fill="${color}"`
                + ` fill-opacity="${opacity}"/>`);
        } else {
            const dash = FigureStrokeGeometry.dashPattern(own.line_style, own.line_width_pt);
            const attributes = [
                `x1="${n(shaftStart[0])}"`, `y1="${n(shaftStart[1])}"`,
                `x2="${n(shaftEnd[0])}"`, `y2="${n(shaftEnd[1])}"`,
                `stroke-width="${n(stroke)}"`, 'stroke-linecap="round"',
            ];
            if (dash) attributes.push(`stroke-dasharray="${n(dash[0] * perPt)} ${n(dash[1] * perPt)}"`);
            if (FigureStrokeGeometry.isFade(own.edge)) {
                // One gradient per annotation, not one per canvas: a gradient in
                // user space carries its own direction, so a shared def would
                // fade every line on the page along the first one's axis.
                const id = `fb-fade-${FigureSchema.escapeHtml(annotation.annotation_id)}`;
                parts.push(`<defs><linearGradient id="${id}" gradientUnits="userSpaceOnUse"`
                    + ` x1="${n(shaftStart[0])}" y1="${n(shaftStart[1])}"`
                    + ` x2="${n(shaftEnd[0])}" y2="${n(shaftEnd[1])}">`
                    + FigureCanvas.fadeStops(own.edge, color, opacity)
                    + "</linearGradient></defs>");
                attributes.push(`stroke="url(#${id})"`);
            } else {
                attributes.push(`stroke="${color}"`, `stroke-opacity="${opacity}"`);
            }
            parts.push(`<line ${attributes.join(" ")}/>`);
        }

        // Heads are drawn at the annotation's own opacity and never at a fade's
        // alpha: a head at the faded end would disappear, which is not what
        // "fade the line" asks for.
        for (const [tip, other, geom] of [[p1, p2, heads[0]], [p2, p1, heads[1]]]) {
            const placed = FigureStrokeGeometry.placeHead(tip, other, geom);
            for (const [from, to] of placed.lines) {
                parts.push(`<line x1="${n(from[0])}" y1="${n(from[1])}"`
                    + ` x2="${n(to[0])}" y2="${n(to[1])}" stroke="${color}"`
                    + ` stroke-opacity="${opacity}" stroke-width="${n(stroke)}"`
                    + ' stroke-linecap="round"/>');
            }
            if (placed.polygon) {
                parts.push(`<polygon points="${points(placed.polygon)}"`
                    + ` fill="${color}" fill-opacity="${opacity}"/>`);
            }
        }

        const boxWidth = Math.abs(width) + pad * 2;
        const boxHeight = Math.abs(height) + pad * 2;
        const style = [
            `left:${this.toPx(geometry.x_mm + Math.min(0, geometry.w_mm)) - pad}px`,
            `top:${this.toPx(geometry.y_mm + Math.min(0, geometry.h_mm)) - pad}px`,
            `width:${boxWidth}px`,
            `height:${boxHeight}px`,
            `z-index:${FigureSchema.stackIndex(this.state.document, "annotation", annotation.z)}`,
        ].join(";");

        return `<div class="fb-annotation fb-annotation-stroke${selected ? " is-selected" : ""}"
                     style="${style}"
                     data-annotation-id="${FigureSchema.escapeHtml(annotation.annotation_id)}">
            <svg width="${boxWidth}" height="${boxHeight}">${parts.join("")}</svg>
            ${this.showHandles(selected)
                ? `<span class="fb-handle fb-handle-point" data-handle="p1"
                          style="left:${x1 - 5}px;top:${y1 - 5}px"></span>
                   <span class="fb-handle fb-handle-point" data-handle="p2"
                          style="left:${x2 - 5}px;top:${y2 - 5}px"></span>` : ""}
        </div>`;
    }

    /** A fade's gradient stops. The colour is constant and only the opacity
     *  ramps -- a ramp to white would be a different colour on a dark page,
     *  and a ramp to transparent is what "fade" means on any background. */
    static fadeStops(edge, color, opacity) {
        const stop = (offset, alpha) =>
            `<stop offset="${offset}" stop-color="${color}" stop-opacity="${alpha * opacity}"/>`;
        if (edge === "fade_both") return stop(0, 0) + stop(0.5, 1) + stop(1, 0);
        if (edge === "fade_start") return stop(0, 0) + stop(1, 1);
        return stop(0, 1) + stop(1, 0);
    }

    // -- selection -------------------------------------------------------

    /**
     * Set or extend the selection.
     *
     * Every id is expanded to its whole visual group on the way in, so a group
     * cannot be half-selected from anywhere -- not from a click, not from a
     * marquee, not from a context menu. Half a group would drag apart under
     * the pointer, which is the one thing grouping exists to prevent.
     */
    select(ids, additive, exact) {
        if (!additive) this.selection.clear();
        // `exact` takes the ids as given, without their groups: the Layers
        // list's member rows and a Cmd-click on the page reach INTO a group,
        // which is how one panel of a layout is cropped or replaced without
        // ungrouping it first.
        for (const id of (exact ? ids : this.expandToGroups(ids))) {
            if (additive && this.selection.has(id)) this.selection.delete(id);
            else this.selection.add(id);
        }
        this.render();
        this.onSelectionChange(Array.from(this.selection));
    }

    /** The visual group holding this panel or annotation, or null. */
    groupFor(id) {
        const groups = this.state.document.groups || {};
        for (const group of Object.values(groups)) {
            if (group.member_ids.includes(id)) return group;
        }
        return null;
    }

    expandToGroups(ids) {
        const out = [];
        const seen = new Set();
        for (const id of ids) {
            const members = this.groupFor(id)?.member_ids || [id];
            for (const member of members) {
                if (seen.has(member)) continue;
                seen.add(member);
                out.push(member);
            }
        }
        return out;
    }

    /**
     * The smallest upright rectangle holding all of these boxes.
     *
     * Negative widths are normalised first, because a line's geometry is a
     * start point and a SIGNED offset -- an arrow drawn right-to-left stores a
     * negative `w_mm`, and taking its `x_mm + w_mm` as a right edge would put
     * the union's left edge to the right of its right one.
     *
     * A rotated box contributes its unrotated bounds. Exact enough: the frame
     * is a handle to grab, and using the true rotated hull would make the frame
     * jump the moment anything in the selection was turned.
     */
    static unionBox(boxes) {
        let left = Infinity;
        let top = Infinity;
        let right = -Infinity;
        let bottom = -Infinity;
        for (const box of boxes) {
            const x = box.x_mm + Math.min(0, box.w_mm);
            const y = box.y_mm + Math.min(0, box.h_mm);
            left = Math.min(left, x);
            top = Math.min(top, y);
            right = Math.max(right, x + Math.abs(box.w_mm));
            bottom = Math.max(bottom, y + Math.abs(box.h_mm));
        }
        if (!Number.isFinite(left)) return null;
        return { x_mm: left, y_mm: top, w_mm: right - left, h_mm: bottom - top };
    }

    /** `unionBox` of whatever is selected right now, or null. */
    selectionUnion() {
        const boxes = [];
        for (const id of this.selection) {
            const panel = this.state.panel(id);
            if (panel && panel.placement) {
                boxes.push(panel.placement);
                continue;
            }
            const annotation = this.state.document.annotations[id];
            if (annotation) boxes.push(annotation.geometry);
        }
        return FigureCanvas.unionBox(boxes);
    }

    selectedPanels() {
        return Array.from(this.selection)
            .map((id) => this.state.panel(id))
            .filter(Boolean);
    }

    selectedAnnotations() {
        return Array.from(this.selection)
            .map((id) => this.state.document.annotations[id])
            .filter(Boolean);
    }

    selectAllOnPage() {
        const panels = FigureSchema.panelsOnPage(this.state.document, this.pageId)
            .filter((panel) => !panel.hidden && !panel.locked)
            .map((panel) => panel.panel_id);
        const annotations = Object.values(this.state.document.annotations)
            .filter((annotation) => annotation.page_id === this.pageId
                                    && !annotation.hidden && !annotation.locked)
            .map((annotation) => annotation.annotation_id);
        this.select(panels.concat(annotations), false);
    }

    // -- gestures --------------------------------------------------------

    surfacePoint(event) {
        // During a drag the rect is read once, not per move: reading it after
        // the previous frame's style writes forced a layout on every
        // pointermove (`_onScroll` drops it when the surface really moves).
        const gesture = this.gesture;
        const rect = (gesture && gesture.rect) || this.surfaceEl.getBoundingClientRect();
        if (gesture && !gesture.rect) gesture.rect = rect;
        return { x: this.toMm(event.clientX - rect.left), y: this.toMm(event.clientY - rect.top) };
    }

    pointerDown(event) {
        if (event.button !== 0) return;

        // Edit Points takes the press first, because while it is open the nodes
        // ARE the object as far as the pointer is concerned. It returns false
        // for a press that landed outside the shape -- having left the mode on
        // the way past -- so clicking another object commits, exits and selects
        // that object rather than requiring Done first.
        if (this.pointEditor?.pointerDown(event)) return;

        // A drawing tool takes the whole surface: while one is armed, a press
        // starts a shape rather than selecting whatever is under it. Tools are
        // one-shot, so this state lasts exactly one gesture.
        if (this.tool && this.tool !== "select") {
            event.preventDefault();
            this.select([], false);
            // The custom modes are not gestures. A polygon is an unbounded
            // number of presses with no drag, so it gets no gesture object at
            // all -- which is also what keeps `pointerUp` and `commitGesture`
            // out of the way of it.
            const mode = FigureCanvas.shapeMode(this.tool);
            if (mode) {
                this.shapeDrawing.pointerDown(event, mode);
                return;
            }
            this.beginGesture("draw", event, {});
            return;
        }

        // The resolution badge is a button ON the panel. Answered before the
        // panel takes the press, or every click on it would start a drag.
        const badge = event.target.closest?.("[data-lowres]");
        if (badge) {
            event.preventDefault();
            this.onResolution(badge.dataset.lowres);
            return;
        }
        // The hover X, likewise: it removes the panel and never selects it.
        const remove = event.target.closest?.("[data-remove-panel]");
        if (remove) {
            event.preventDefault();
            event.stopPropagation();
            this.removeObjects([remove.dataset.removePanel]);
            return;
        }

        const handle = event.target.closest?.(".fb-handle");
        let panelEl = event.target.closest?.(".fb-panel");
        let annotationEl = event.target.closest?.(".fb-annotation");
        // Inside an outline shape that is not selected: whatever shows through
        // it takes the press, if anything does; otherwise the shape does.
        if (event.target.classList?.contains("fb-shape-body") && annotationEl
            && !this.selection.has(annotationEl.dataset.annotationId)) {
            const below = this.objectBelow(event, annotationEl);
            if (below) {
                panelEl = below.closest(".fb-panel");
                annotationEl = panelEl ? null : below.closest(".fb-annotation");
            }
        }

        // The multi-selection frame is a sibling of the objects, not a wrapper
        // round them, so its handles are inside neither -- and it is asked
        // first because it is drawn over them.
        if (handle && event.target.closest?.(".fb-selection-union")) {
            event.preventDefault();
            this.beginGesture("resize", event, { handle: handle.dataset.handle });
            return;
        }

        // The second press comes first, ahead of the handle, and ahead of the
        // move: a one-line caption at 14 pt is about twenty pixels tall, so its
        // handles cover most of it, and "wherever in the object you pressed
        // twice" is the only rule that opens it every time.
        const id = panelEl ? panelEl.dataset.panelId
            : (annotationEl ? annotationEl.dataset.annotationId : null);
        const classes = annotationEl?.classList;
        const opens = classes?.contains("fb-annotation-text")
            ? () => this.onEditText(id)
            : (classes?.contains("fb-annotation-shape")
                ? () => this.onEditPoints(id)
                : (panelEl ? () => this.onEditPanel(id) : null));
        if (this.secondPress(event, id) && opens) {
            event.preventDefault();
            this._press = null;
            opens();
            return;
        }

        if (handle && (panelEl || annotationEl)) {
            event.preventDefault();
            const kind = handle.dataset.handle === "rotate" ? "rotate" : "resize";
            this.beginGesture(kind, event, { handle: handle.dataset.handle });
            return;
        }
        if (panelEl || annotationEl) {
            // Cmd/Ctrl-click reaches into a group and takes one member.
            const deep = event.metaKey || event.ctrlKey;
            if (!this.selection.has(id)) this.select([id], event.shiftKey, deep);
            else if (deep && this.selection.size > 1 && !event.shiftKey) {
                this.select([id], false, true);
            }
            else if (event.shiftKey) { this.select([id], true); return; }
            event.preventDefault();
            this.beginGesture("move", event, {});
            return;
        }
        // Empty page: a marquee, or a click that clears the selection.
        this.select([], false);
        this.beginGesture("marquee", event, {});
    }

    /** The topmost element under the pointer that belongs to another object,
     *  skipping the insides of other outline shapes, or null. */
    objectBelow(event, self) {
        const stack = document.elementsFromPoint?.(event.clientX, event.clientY) || [];
        for (const element of stack) {
            if (!this.surfaceEl.contains(element) || element.classList.contains("fb-shape-body")) continue;
            const owner = element.closest(".fb-panel, .fb-annotation");
            if (owner && owner !== self) return element;
        }
        return null;
    }

    /**
     * Is this press the second half of a double-click on the same object?
     *
     * Asked here rather than answered by a `dblclick` listener, and that is the
     * whole of the fix. Three separate things were breaking that listener, all
     * of them still true of this file:
     *
     *   * the first press SELECTS, selecting re-renders, and `render()` rewrites
     *     the surface -- so the two clicks have different targets and the event
     *     is retargeted to the surface, where `closest` finds nothing;
     *   * the recovery for that was `elementFromPoint`, which answers with the
     *     topmost element at the point -- and the floating bar the first click
     *     just opened is in the overlay ABOVE the page, so whenever it lands
     *     over the object the handler bailed;
     *   * `pointerdown` is default-prevented on every press that lands on an
     *     object (see below), which suppresses the compatibility mouse events a
     *     double-click is derived from.
     *
     * A press knows what it hit, before any of that: `event.target` at
     * `pointerdown` is the element that was pressed, the surface has not been
     * rewritten yet, and nothing has been drawn over it. What it does not know
     * is that a press happened here a moment ago, which is the one thing kept
     * here.
     *
     * The identity is the OBJECT, not the element -- the element the second
     * press lands on is a different one from the first, freshly rendered, and
     * comparing elements is exactly what does not work.
     */
    secondPress(event, id) {
        const previous = this._press;
        this._press = id
            ? { id: id, at: event.timeStamp, x: event.clientX, y: event.clientY }
            : null;
        return Boolean(id && previous && previous.id === id
            && event.timeStamp - previous.at < FigureCanvas.DOUBLE_PRESS_MS
            && Math.abs(event.clientX - previous.x) <= FigureCanvas.DOUBLE_PRESS_PX
            && Math.abs(event.clientY - previous.y) <= FigureCanvas.DOUBLE_PRESS_PX);
    }

    /** The platform's own double-click interval is not readable from a page, so
     *  this is the usual default. The distance is what keeps a drag that
     *  happened to end where it started from reading as a double-click. */
    static get DOUBLE_PRESS_MS() { return 400; }
    static get DOUBLE_PRESS_PX() { return 4; }

    beginGesture(kind, event, extra) {
        this.onGesture(true, kind);
        const origin = this.surfacePoint(event);
        this.gesture = {
            kind: kind,
            origin: origin,
            current: origin,
            moved: false,
            handle: extra.handle || null,
            // The starting geometry of everything being moved, captured once:
            // reading it back off the DOM each frame would compound rounding
            // and make a long drag drift.
            items: this.gestureItems(),
        };
        // What a multi-selection resize scales, captured with the members: the
        // frame the user grabbed, before any of this drag moved it.
        if (kind === "resize" && this.gesture.items.length > 1) {
            this.gesture.union = FigureCanvas.unionBox(
                this.gesture.items.map((item) => item.start));
        }
    }

    gestureItems() {
        const items = [];
        for (const id of this.selection) {
            if (!this.isEditable(id)) continue;
            const panel = this.state.panel(id);
            if (panel && panel.placement) {
                items.push({ kind: "panel", id: id, start: { ...panel.placement } });
                continue;
            }
            const annotation = this.state.document.annotations[id];
            if (annotation) {
                items.push({ kind: "annotation", id: id, start: { ...annotation.geometry } });
            }
        }
        return items;
    }

    pointerMove(event) {
        if (this.shapeDrawing?.pointerMove(event)) return;
        if (this.pointEditor?.pointerMove(event)) return;
        if (!this.gesture) return;
        // One preview per frame, from the latest position. A mouse or a
        // trackpad sends pointermoves faster than the screen draws, and each
        // one wrote styles and moved guides that the next one overwrote
        // before anything was painted.
        this._pendingMove = { clientX: event.clientX, clientY: event.clientY, shiftKey: event.shiftKey };
        // Without frames (a test harness, a hidden page) the move applies now.
        if (typeof requestAnimationFrame !== "function") this.flushMove();
        else if (!this._moveFrame) {
            this._moveFrame = requestAnimationFrame(() => this.flushMove());
        }
    }

    /** Apply the latest pointer position to the gesture (see `pointerMove`). */
    flushMove() {
        if (this._moveFrame && typeof cancelAnimationFrame === "function") cancelAnimationFrame(this._moveFrame);
        this._moveFrame = 0;
        const event = this._pendingMove;
        this._pendingMove = null;
        if (!event || !this.gesture) return;
        this.gesture.previewed = true;
        this.gesture.current = this.surfacePoint(event);
        const dx = this.gesture.current.x - this.gesture.origin.x;
        const dy = this.gesture.current.y - this.gesture.origin.y;
        if (Math.abs(dx) > 0.2 || Math.abs(dy) > 0.2) this.gesture.moved = true;

        if (this.gesture.kind === "move") this.previewMove(dx, dy, event.shiftKey);
        else if (this.gesture.kind === "resize") this.previewResize(dx, dy, event.shiftKey);
        else if (this.gesture.kind === "marquee") this.previewMarquee();
        else if (this.gesture.kind === "draw") this.previewDraw(event.shiftKey);
        else if (this.gesture.kind === "rotate") this.previewRotate(event.shiftKey);
    }

    pointerUp(event) {
        // Both modes own the pointer outright while they are running. Asked in
        // the same order as in `pointerDown`, and before the gesture, because
        // during either of them `this.gesture` is null anyway -- the armed-tool
        // branch returns before `beginGesture` ever runs.
        if (this.shapeDrawing?.pointerUp(event)) return;
        if (this.pointEditor?.pointerUp(event)) return;
        // The last move has to land before the release is read.
        if (this._pendingMove) this.flushMove();
        const gesture = this.gesture;
        this.gesture = null;
        if (!gesture) return;
        this.onGesture(false, gesture.kind);
        this.clearGuides();
        // A press that turned into a drag cannot be the first half of a double
        // click, however quickly the next one follows it.
        if (gesture.moved) this._press = null;

        if (gesture.kind === "draw") {
            this.finishDraw(gesture);
            return;
        }
        if (gesture.kind === "marquee") {
            this.finishMarquee(gesture);
            return;
        }
        if (!gesture.moved) {
            // A press that never left its spot draws nothing new: the select
            // in `pointerDown` already rendered. Only a sub-threshold wobble
            // that was previewed needs putting back.
            if (gesture.previewed) this.render();
            return;
        }
        this.commitGesture(gesture);
    }

    /**
     * Write the provisional positions straight onto the elements.
     *
     * Inline styles rather than a re-render: a re-render per pointer move
     * rebuilds the markup of every object on the page (the pictures are kept,
     * `replaceKeepingImages`, but the rest is not free), and a smooth drag
     * would turn into a slideshow.
     */
    previewMove(dx, dy, disableSnap) {
        const snapped = disableSnap ? { dx, dy } : this.snapMove(dx, dy);
        for (const item of this.gesture.items) {
            this.previewBox(item, {
                ...item.start,
                x_mm: item.start.x_mm + snapped.dx,
                y_mm: item.start.y_mm + snapped.dy,
            });
        }
        this.gesture.delta = snapped;
        if (this.selection.size > 1) {
            const union = FigureCanvas.unionBox(this.gesture.items.map((item) => item.start));
            if (union) {
                this.moveUnionFrame({ ...union,
                                      x_mm: union.x_mm + snapped.dx,
                                      y_mm: union.y_mm + snapped.dy });
            }
        }
    }

    /** Angles a rotation snaps to with Shift held, in degrees. */
    static get ROTATE_STEP() { return 15; }

    /**
     * Turn the selection to follow the pointer.
     *
     * The angle added is how far the pointer has SWEPT about the box's centre
     * since it went down -- not its bearing from that centre.
     *
     * The bearing is what this did, plus ninety degrees, and the ninety was the
     * tell: it was there because the one place a rotation could start was the
     * handle standing straight up from the box, so "pointer due north" had to
     * mean "at rest". Start the same drag from the top-right corner instead and
     * the object snaps forty-five degrees before it has moved at all. A sweep
     * has no such constant to get wrong: wherever the drag begins, the object
     * turns by what the hand does, which also makes Shift snap the RESULT to
     * fifteen degrees rather than snapping the pointer's bearing to it.
     *
     * Nothing is lost from the handle, either. It stands due north of a box at
     * rest, so its sweep and its bearing agree to within the pixel the pointer
     * grabbed it at.
     *
     * Wrapping past 180 degrees needs no special case: an `atan2` difference
     * that jumps by a turn is still congruent modulo one, and the last line
     * takes it modulo one.
     */
    previewRotate(snap) {
        let shown = null;
        for (const item of this.gesture.items) {
            const centre = { x: item.start.x_mm + item.start.w_mm / 2,
                             y: item.start.y_mm + item.start.h_mm / 2 };
            let degrees = (item.start.rotation || 0) + FigureCanvas.sweep(
                centre, this.gesture.origin, this.gesture.current);
            if (snap) {
                degrees = Math.round(degrees / FigureCanvas.ROTATE_STEP)
                          * FigureCanvas.ROTATE_STEP;
            }
            degrees = Math.round(((degrees % 360) + 360) % 360 * 10) / 10;
            item.rotation = degrees;
            if (shown === null) shown = degrees;
            const element = this.elementFor(item);
            if (element) {
                element.style.transform = `rotate(${degrees}deg)`;
                element.style.transformOrigin = "center";
            }
        }
        // Nothing is committed until the pointer comes up, so the Transform
        // panel has no document to read this off -- it is told. Without this
        // the number sits at the angle the object USED to be at for the whole
        // of the drag, which is the one moment anybody is watching it.
        if (shown !== null) this.onRotatePreview(shown);
    }

    /** How far the pointer has swung about a centre, in degrees, between where
     *  it went down and where it is now. */
    static sweep(centre, from, to) {
        return (Math.atan2(to.y - centre.y, to.x - centre.x)
                - Math.atan2(from.y - centre.y, from.x - centre.x)) * 180 / Math.PI;
    }

    previewResize(dx, dy, keepAspect) {
        if (this.gesture.union) {
            this.previewGroupResize(dx, dy, keepAspect);
            return;
        }
        const handle = this.gesture.handle;
        for (const item of this.gesture.items) {
            this.previewBox(item, this.resizedBox(
                item.start, handle, dx, dy, keepAspect, this.annotationFor(item)));
        }
    }

    /**
     * Size a whole selection as if it were one object.
     *
     * Resizing each member on its own anchor -- which is what this used to do
     * -- is not a group resize at all: every object grows from its own corner,
     * so the gaps between them stay exactly the same while the objects double,
     * and a carefully spaced row of four panels comes out overlapping. What the
     * user means by dragging the corner of a selection is that the whole
     * ARRANGEMENT scales, gaps included.
     *
     * So the scale factors are taken from the frame and applied to every
     * member's CENTRE as well as its size. Centre mapping rather than corner
     * mapping because it is the reading that survives the awkward cases: a
     * line's `w_mm` is a signed offset and keeps its direction through a
     * multiplication, and a rotated box keeps its angle with its middle in the
     * right place. For a non-uniform drag a rotated member's unrotated bounds
     * are what scale, which is what every mainstream drawing tool does with
     * one; an exact answer would have to shear, and a figure has no way to
     * store a sheared box.
     */
    previewGroupResize(dx, dy, keepAspect) {
        const gesture = this.gesture;
        const union = gesture.union;
        const handle = gesture.handle;
        if (!union || !union.w_mm || !union.h_mm) return;

        // Only the SCALE comes from resizedBox. Its own minimum-size clamp is
        // about one object of a known kind; here it would fight the per-member
        // floors below, and its anchoring is redone from the frame anyway.
        const raw = this.resizedBox(union, handle, dx, dy, keepAspect, null);
        let sx = raw.w_mm / union.w_mm;
        let sy = raw.h_mm / union.h_mm;

        // Nothing in the group may be shrunk under its own floor. Clamped on
        // the GROUP scale rather than per member: clamping members separately
        // is what breaks the proportions this exists to keep.
        for (const item of gesture.items) {
            const floor = this.floorFor(item);
            if (floor === null) continue;
            const w = Math.abs(item.start.w_mm);
            const h = Math.abs(item.start.h_mm);
            if (w > 0 && w * sx < floor) sx = floor / w;
            if (h > 0 && h * sy < floor) sy = floor / h;
        }
        // An aspect-locked drag stays locked after the clamp, or the floor that
        // stopped one axis would quietly free the other.
        if (handle.length === 2 && !keepAspect) {
            sx = Math.max(sx, sy);
            sy = sx;
        }

        const width = union.w_mm * sx;
        const height = union.h_mm * sy;
        const x = handle.includes("w") ? union.x_mm + union.w_mm - width : union.x_mm;
        const y = handle.includes("n") ? union.y_mm + union.h_mm - height : union.y_mm;

        for (const item of gesture.items) {
            const start = item.start;
            const w = start.w_mm * sx;
            const h = start.h_mm * sy;
            const cx = x + (start.x_mm + start.w_mm / 2 - union.x_mm) * sx;
            const cy = y + (start.y_mm + start.h_mm / 2 - union.y_mm) * sy;
            this.previewBox(item, { ...start,
                                    x_mm: cx - w / 2, y_mm: cy - h / 2,
                                    w_mm: w, h_mm: h });
        }
        this.moveUnionFrame({ x_mm: x, y_mm: y, w_mm: width, h_mm: height });
    }

    /** The smallest this object may be made, or null for the ones with no
     *  floor at all -- a line is allowed to be a hair long, and 5mm of
     *  minimum would stop anyone drawing a short one. Same values
     *  `resizedBox` uses for a single object. */
    floorFor(item) {
        const annotation = this.annotationFor(item);
        if (!annotation) return FigureCanvas.MIN_SIZE_MM;
        if (FigureCanvas.isStrokeType(annotation.type)) return null;
        if (annotation.type === "text") return FigureCanvas.MIN_TEXT_MM;
        if (annotation.type === "shape") return FigureCanvas.MIN_SHAPE_MM;
        return FigureCanvas.MIN_SIZE_MM;
    }

    /** Keep the selection frame under the pointer during a gesture. It is drawn
     *  from committed geometry by `render`, which does not run again until the
     *  gesture ends. */
    moveUnionFrame(box) {
        const element = this.surfaceEl.querySelector(".fb-selection-union");
        if (!element) return;
        element.style.left = this.toPx(box.x_mm) + "px";
        element.style.top = this.toPx(box.y_mm) + "px";
        element.style.width = this.toPx(box.w_mm) + "px";
        element.style.height = this.toPx(box.h_mm) + "px";
    }

    /** Whether this resize is the user taking a text box's height into their
     *  own hands -- any handle that changes the height, on a box that was
     *  following its contents. */
    clearsAutofit(item, gesture) {
        const annotation = this.annotationFor(item);
        return Boolean(annotation) && annotation.type === "text"
            && annotation.style.autofit
            && /[ns]/.test(gesture.handle || "");
    }

    /** The annotation an in-flight gesture item refers to, or null. */
    annotationFor(item) {
        return item.kind === "panel"
            ? null : (this.state.document.annotations[item.id] || null);
    }

    /**
     * Show one item at a provisional box, and remember it.
     *
     * The box is stored on the gesture item as well as written to the DOM, so
     * the commit reads a number rather than parsing a style back -- which
     * matters for lines, whose element is not their geometry (see
     * strokeMarkup).
     *
     * Ordinary items get inline styles rather than a re-render: re-rendering
     * per pointer move rebuilds every object's markup on the page and turns a
     * smooth drag into a slideshow. A line has no <img> and cannot be expressed as four
     * style properties, so it is the one thing redrawn each frame.
     */
    previewBox(item, box) {
        item.box = box;
        const element = this.elementFor(item);
        if (!element) return;
        if (element.classList.contains("fb-annotation-stroke")) {
            const annotation = this.state.document.annotations[item.id];
            if (!annotation) return;
            element.outerHTML = this.strokeMarkup({ ...annotation, geometry: box });
            return;
        }
        element.style.left = this.toPx(box.x_mm) + "px";
        element.style.top = this.toPx(box.y_mm) + "px";
        if (this.gesture.kind === "resize") {
            element.style.width = this.toPx(box.w_mm) + "px";
            element.style.height = this.toPx(box.h_mm) + "px";
        }
    }

    /**
     * The box a resize produces.
     *
     * Corner handles keep the aspect ratio by DEFAULT and free it with Shift,
     * which is the opposite of most drawing tools and the right way round here:
     * a panel's aspect ratio is the shape of the region it shows, and changing
     * it silently squashes the tissue. Edge handles are single-axis by
     * definition and ignore the modifier.
     *
     * `p1` and `p2` are a line's two ENDS, and they are a different kind of
     * handle: the geometry of a line is a start point and an offset, so w and h
     * are legally negative and the minimum-size clamp below must not apply --
     * a line is allowed to be a hair thick, and clamping it to 5mm would stop
     * anyone drawing a horizontal one.
     */
    resizedBox(start, handle, dx, dy, freeAspect, annotation) {
        let { x_mm: x, y_mm: y, w_mm: w, h_mm: h } = start;
        const isText = Boolean(annotation) && annotation.type === "text";
        // An annotation's angle is on its geometry; a panel's is on its
        // placement, which is what `start` is for a panel.
        const rotation = (annotation ? annotation.geometry.rotation : start.rotation) || 0;

        // A rotated box resizes along ITS OWN axes, so the pointer's movement is
        // turned back through the angle before any of the arithmetic below sees
        // it. Without this, dragging the corner of a box rotated 45 degrees
        // moves it diagonally instead of widening it. Inert for the two endpoint
        // handles: rotation is not supported on a line and is always zero there.
        if (rotation) {
            const turned = FigureCanvas.turn(dx, dy, -rotation);
            dx = turned.x;
            dy = turned.y;
        }

        // Shift on an endpoint snaps the LINE to a multiple of 45 degrees, not
        // the pointer's delta -- what the user is aiming at is the angle of the
        // line, and snapping the delta would only make a shallow drag flat while
        // leaving the line wherever the other end happened to be. Anchored at
        // the end that is NOT moving, which for `p1` is the far end of the
        // stored offset. Same projection as `drawBox`, from the same helper.
        if (handle === "p1") {
            if (freeAspect) {
                const back = FigureShapeGeometry.constrainDelta(dx - w, dy - h);
                return { ...start, x_mm: x + w + back.x, y_mm: y + h + back.y,
                         w_mm: -back.x, h_mm: -back.y };
            }
            return { ...start, x_mm: x + dx, y_mm: y + dy, w_mm: w - dx, h_mm: h - dy };
        }
        if (handle === "p2") {
            if (freeAspect) {
                const along = FigureShapeGeometry.constrainDelta(w + dx, h + dy);
                return { ...start, w_mm: along.x, h_mm: along.y };
            }
            return { ...start, w_mm: w + dx, h_mm: h + dy };
        }

        // Text inverts the modifier. The aspect lock exists because a panel's
        // shape is the shape of the region it shows and squashing it is a
        // scientific error -- a text box has no such invariant, and locking it
        // would mean widening a caption also made it taller, which `autofit`
        // then immediately undoes.
        const corner = handle.length === 2;
        if (corner && (isText ? freeAspect : !freeAspect)) {
            // Drive both axes from whichever the pointer moved further along,
            // so the shape follows the gesture rather than snapping between
            // two interpretations of it.
            const aspect = start.w_mm / start.h_mm;
            const signX = handle.includes("w") ? -1 : 1;
            const signY = handle.includes("n") ? -1 : 1;
            const byWidth = signX * dx;
            const byHeight = signY * dy * aspect;
            const grow = Math.abs(byWidth) >= Math.abs(byHeight) ? byWidth : byHeight;
            dx = signX * grow;
            dy = signY * (grow / aspect);
        }

        if (handle.includes("w")) { x = start.x_mm + dx; w = start.w_mm - dx; }
        if (handle.includes("e")) { w = start.w_mm + dx; }
        if (handle.includes("n")) { y = start.y_mm + dy; h = start.h_mm - dy; }
        if (handle.includes("s")) { h = start.h_mm + dy; }

        // A shape gets the small floor too, and for a related reason: the
        // picker offers a bar at 8:1, so a 30mm one is under 4mm tall and the
        // panel floor would inflate it on the first resize.
        const smallest = isText ? FigureCanvas.MIN_TEXT_MM
            : (annotation && annotation.type === "shape" ? FigureCanvas.MIN_SHAPE_MM
                                                        : FigureCanvas.MIN_SIZE_MM);
        if (w < smallest) { if (handle.includes("w")) x -= smallest - w; w = smallest; }
        if (h < smallest) { if (handle.includes("n")) y -= smallest - h; h = smallest; }
        if (!rotation) return { ...start, x_mm: x, y_mm: y, w_mm: w, h_mm: h };

        // The box is drawn from its top-left and then turned about its own
        // CENTRE, so a resize that moves the centre also swings the corner the
        // user is not touching. Put the centre where the rotated geometry says
        // it belongs, and the anchored corner stays under the pointer's
        // opposite number instead of sliding away as the box grows.
        const shift = FigureCanvas.turn(
            (x - start.x_mm) + (w - start.w_mm) / 2,
            (y - start.y_mm) + (h - start.h_mm) / 2, rotation);
        return { ...start,
                 x_mm: start.x_mm + (start.w_mm - w) / 2 + shift.x,
                 y_mm: start.y_mm + (start.h_mm - h) / 2 + shift.y,
                 w_mm: w, h_mm: h };
    }

    /** A vector turned clockwise by `degrees`, in page coordinates (y down). */
    static turn(x, y, degrees) {
        const radians = degrees * Math.PI / 180;
        const cos = Math.cos(radians);
        const sin = Math.sin(radians);
        return { x: x * cos - y * sin, y: x * sin + y * cos };
    }

    previewMarquee() {
        const { origin, current } = this.gesture;
        this.showMarquee({
            x: Math.min(origin.x, current.x), y: Math.min(origin.y, current.y),
            w: Math.abs(current.x - origin.x), h: Math.abs(current.y - origin.y),
        });
    }

    finishMarquee(gesture) {
        this.showMarquee(null);
        if (!gesture.moved) return;
        const box = {
            x: Math.min(gesture.origin.x, gesture.current.x),
            y: Math.min(gesture.origin.y, gesture.current.y),
            w: Math.abs(gesture.current.x - gesture.origin.x),
            h: Math.abs(gesture.current.y - gesture.origin.y),
        };
        // Intersecting rather than fully-enclosed: on a page where panels butt
        // up against each other, "fully enclosed" means a marquee has to be
        // drawn outside the page to catch the edge ones.
        const hits = FigureSchema.panelsOnPage(this.state.document, this.pageId)
            .filter((panel) => !panel.hidden && !panel.locked)
            .filter((panel) => {
                const place = panel.placement;
                return place.x_mm < box.x + box.w && place.x_mm + place.w_mm > box.x
                    && place.y_mm < box.y + box.h && place.y_mm + place.h_mm > box.y;
            })
            .map((panel) => panel.panel_id);
        // Annotations are caught too. They were not, and a marquee that swept
        // over an arrow and left it behind made grouping an image with its
        // label impossible to do by dragging.
        const annotations = Object.values(this.state.document.annotations)
            .filter((annotation) => {
                if (annotation.page_id !== this.pageId) return false;
                if (annotation.hidden || annotation.locked) return false;
                const g = annotation.geometry;
                const left = g.x_mm + Math.min(0, g.w_mm);
                const top = g.y_mm + Math.min(0, g.h_mm);
                return left < box.x + box.w && left + Math.abs(g.w_mm) > box.x
                    && top < box.y + box.h && top + Math.abs(g.h_mm) > box.y;
            })
            .map((annotation) => annotation.annotation_id);
        this.select(hits.concat(annotations), false);
    }

    // -- drawing -----------------------------------------------------------

    /**
     * Arm a drawing tool, or go back to selecting.
     *
     * One-shot: `finishDraw` puts it back to "select" the moment something has
     * been placed. A mode that persisted would be a canvas where the next click
     * on a panel drew a rectangle on top of it, and the only clue would be a
     * pressed button in the rail 200 pixels away.
     */
    setTool(name) {
        // Idempotent, and called on every tool change: a half-drawn polygon
        // belongs to the tool that started it, so switching away has to end it
        // rather than leave a rubber band chasing the pointer.
        this.shapeDrawing?.cancel();
        this.tool = name && name !== "select" ? name : null;
        this.surfaceEl.classList.toggle("is-drawing", Boolean(this.tool));
    }

    /** Default size for a shape placed with a click rather than a drag, in mm. */
    static get DRAW_DEFAULT_MM() { return { w: 30, h: 18 }; }

    previewDraw(constrain) {
        const type = this.tool;
        const box = this.drawBox(constrain, this.gesture, type);
        if (!this.guideEl) return;
        // Into the guides layer rather than the surface: the surface is what
        // render() replaces, and the provisional shape is not part of the
        // document until the pointer comes up.
        const preset = FigureCanvas.shapePreset(type);
        const overlay = FigureCanvas.lineTool(type);
        if (overlay) {
            this._guides = null;
            this.guideEl.innerHTML = this.strokeMarkup({
                annotation_id: "__draft", type: "line", z: 999,
                geometry: { ...box, rotation: 0 },
                // The variant's own keys, not just the drawing defaults. Without
                // them the Dashed and Double-arrow tools preview as a plain
                // line and only become what was asked for on release, which is
                // after the decision the preview exists to inform.
                style: { ...this.drawStyle("line"), ...overlay },
            });
        } else if (preset) {
            // The real thing, not an outline of its box. A pentagon previewed
            // as a rectangle is a preview of the wrong shape, and the moment it
            // matters is the moment the user is deciding how big to make it.
            this._guides = null;
            this.guideEl.innerHTML = this.annotationMarkup({
                annotation_id: "__draft", type: "shape", z: 999,
                geometry: { ...box, rotation: 0 },
                shape: { preset: preset.id, closed: preset.closed, nodes: preset.nodes },
                style: this.drawStyle("shape"),
            });
        } else {
            // The KIND, not the tool: `text:heading` in a class name is a
            // selector nothing can be written against, and the draft box is the
            // same dashed rectangle whichever of the three armed it.
            const kind = FigureCanvas.textTool(type) ? "text" : type;
            this._guides = null;
            this.guideEl.innerHTML = `<span class="fb-draft fb-draft-${kind}"
                style="left:${this.toPx(box.x_mm)}px;top:${this.toPx(box.y_mm)}px;
                       width:${this.toPx(box.w_mm)}px;height:${this.toPx(box.h_mm)}px"></span>`;
        }
    }

    /**
     * The geometry a draw gesture describes.
     *
     * Rectangles and ellipses are normalised -- dragging up and left gives a
     * box, not a negative one. Lines and arrows are NOT: their w/h is the
     * offset to the far end, and normalising it would point every arrow down
     * and to the right whichever way it was drawn.
     *
     * Both the gesture and the tool are ARGUMENTS rather than `this.gesture`
     * and `this.tool`, because the one caller that matters has already cleared
     * both: `pointerUp` nulls the gesture before it hands it on, and
     * `finishDraw` releases the tool before it asks for the geometry. Reading
     * the fields here threw on every shape drawn, and would have pointed every
     * arrow down-and-right if it had not.
     */
    drawBox(constrain, gesture, type) {
        const { origin, current } = gesture;
        const stroke = FigureCanvas.lineTool(type) !== null;
        let dx = current.x - origin.x;
        let dy = current.y - origin.y;
        if (constrain) {
            // Shift gives a line at a multiple of 45 degrees, or the shape's OWN
            // proportions -- which for a panel and for the presets that have no
            // proportions of their own is a square, the thing the modifier means
            // everywhere else. Forcing 1:1 on a capsule or a bar would give back
            // neither the shape the picker drew nor anything the user asked for.
            //
            // Snapped by PROJECTION onto the chosen axis, not by zeroing the
            // smaller component: zeroing turns a 40mm diagonal drag into a 40mm
            // horizontal one, so the far end travels further than the pointer
            // did. Shared with the point editor -- one Shift, one meaning.
            if (stroke) {
                ({ x: dx, y: dy } = FigureShapeGeometry.constrainDelta(dx, dy));
            } else {
                const aspect = (FigureCanvas.shapePreset(type) || { aspect: 1 }).aspect;
                const size = Math.max(Math.abs(dx), Math.abs(dy) * aspect);
                dx = Math.sign(dx || 1) * size;
                dy = Math.sign(dy || 1) * size / aspect;
            }
        }
        if (stroke) {
            return { x_mm: origin.x, y_mm: origin.y, w_mm: dx, h_mm: dy };
        }
        return {
            x_mm: Math.min(origin.x, origin.x + dx),
            y_mm: Math.min(origin.y, origin.y + dy),
            w_mm: Math.abs(dx),
            h_mm: Math.abs(dy),
        };
    }

    /**
     * The style a newly drawn annotation starts with.
     *
     * The FAMILY and the colour come from the document's own defaults, so a
     * figure set in Times does not place a Helvetica caption. The SIZE does
     * not, and that is the correction: this asked for `label_size_pt`, which is
     * the size of the letter "A" in the corner of a panel. A caption inherited
     * it and came out at 10 pt -- typeset for the inside of an image, while
     * sitting beside one. The document's `font_size_pt` would have been no
     * better: it is 8 pt, and it is the legend and scale-bar type, small for
     * the same reason.
     *
     * So a text box starts at a reading size of its own, and whoever wants
     * something else changes it in the sidebar -- which is where the number now
     * is, in a stepper, rather than nowhere.
     */
    drawStyle(kind) {
        const style = this.state.document.settings.style;
        return {
            // Shapes, lines and arrows start white: they are drawn over
            // images, which are mostly dark. Text keeps the figure's text
            // color, because it is mostly set on the white page.
            color: kind === "text" || kind === undefined
                ? (style.text_color || "#000000") : FigureCanvas.DRAW_COLOR,
            fill: "",
            line_width_pt: 0.75,
            font_size_pt: FigureRichText.DEFAULT_SIZE_PT,
            font_family: FigureRichText.family(style.font_family),
            align: "left",
            valign: "top",
            autofit: true,
            opacity: 1,
            // The stroke keys, present whatever is being drawn -- the same
            // argument the schema makes for normalising them on every kind.
            // `style` is deep-merged, so a key that is sometimes absent is a key
            // that is sometimes STALE, and a draft missing them renders with
            // `undefined` in half its SVG attributes.
            line_style: "solid",
            start_head: "none",
            end_head: "none",
            head_size_pt: 0,
            edge: "standard",
        };
    }

    /**
     * Commit whatever was drawn.
     *
     * A click with no drag still places something, at a default size: a tool
     * that silently did nothing unless the pointer travelled far enough is a
     * tool people press twice and then give up on.
     */
    finishDraw(gesture) {
        const type = this.tool;
        this.setTool(null);
        this.onToolFinished();
        this.clearGuides();
        if (!type || !this.pageId) return;

        const preset = FigureCanvas.shapePreset(type);
        const overlay = FigureCanvas.lineTool(type);
        const text = FigureCanvas.textTool(type);
        let box = this.drawBox(false, gesture, type);
        if (!gesture.moved) {
            const size = FigureCanvas.DRAW_DEFAULT_MM;
            box = overlay
                ? { x_mm: gesture.origin.x, y_mm: gesture.origin.y, w_mm: size.w, h_mm: 0 }
                : { x_mm: gesture.origin.x, y_mm: gesture.origin.y,
                    // A text box's default width follows its TYPE SIZE, so all
                    // three of the card's styles place a box about twelve
                    // characters across. The 30 mm literal is right for the
                    // body style and only for it: a heading is twice the size,
                    // so the same box held five characters a line and a title
                    // typed into it came out as a column.
                    w_mm: text ? size.w * (text.size_pt
                                           / FigureRichText.DEFAULT_SIZE_PT)
                               : size.w,
                    // One line at the tool's own size, computed rather than the
                    // 8 mm literal this used to be: that was two lines of 8 pt
                    // type, and at 14 pt it is not quite one -- so the box a
                    // click placed was shorter than the text it was about to
                    // hold. `autofit` grows it as soon as there are words in
                    // it; this only has to be right for the empty one.
                    //
                    // A shape takes its OWN proportions instead, so clicking
                    // the bar in the picker places a bar and not a rectangle.
                    h_mm: text
                        ? text.size_pt * FigureRichText.MM_PER_PT
                          * FigureRichText.LINE_HEIGHT
                        : (preset ? size.w / preset.aspect : size.h) };
        }

        const annotation = {
            annotation_id: FigureSchema.newAnnotationId(),
            // Every new stroke is a `line`, whichever variant was armed and even
            // when the armed tool was called "arrow". `arrow` is superseded the
            // way `rect` and `ellipse` were by `shape`: still readable forever,
            // never created again, and drawn through the same pipeline -- the
            // difference between the two was only ever a head.
            // Every text style is a plain `text` annotation. The card's rows
            // are a starting point, not a kind: nothing downstream knows or
            // needs to know which one placed this box.
            type: preset ? "shape" : (overlay ? "line" : (text ? "text" : type)),
            page_id: this.pageId,
            geometry: { ...box, rotation: 0 },
            text: "",
            // Written here rather than left for the server so that the local
            // draft is already in the shape the canvas draws from.
            ...(text ? { rich: FigureRichText.normalize("", null) } : {}),
            // The nodes are COPIED out of the definition and never shared with
            // it. Edit Points mutates this list in place, and a preset table
            // edited through a shared reference would change every shape of
            // that kind already on the page -- and the picker's icon with it.
            ...(preset ? { shape: { preset: preset.id, closed: preset.closed,
                                    nodes: FigureCanvas.copyNodes(preset.nodes) } } : {}),
            // The style's SIZE is the text tool's; its marks are not. Bold is
            // a property of characters here, not of boxes, and there are none
            // yet -- so the weight travels with the editor instead, and lands
            // on the first thing typed. See FigureTextEditor.open.
            style: { ...this.drawStyle(text ? "text" : "shape"), ...(overlay || {}),
                     ...(text ? { font_size_pt: text.size_pt } : {}) },
            z: this.nextAnnotationZ(),
        };
        this.state.commit(
            [{ op: "add_annotation", annotation: annotation }],
            (draft) => { draft.annotations[annotation.annotation_id] = annotation; });
        this.select([annotation.annotation_id], false);
        // A text box placed with nothing in it is invisible, so the editor opens
        // on it straight away -- placing text and typing it are one action.
        if (text) this.onEditText(annotation.annotation_id, { marks: text.marks });
    }

    nextAnnotationZ() {
        return FigureSchema.nextZ(this.state.document, this.pageId, "annotation");
    }

    commitGesture(gesture) {
        const moves = [];
        const annotationOps = [];
        // Panels this gesture places itself. A linked move must not write one
        // of them back to its OLD position: with two panels of a row selected,
        // each one's linked moves would undo the other's, and the last wins.
        const placed = new Set(gesture.items
            .filter((item) => item.kind === "panel").map((item) => item.id));
        for (const item of gesture.items) {
            // The provisional box the preview computed, if there was one. Read
            // in preference to the DOM because a line's element is its
            // NORMALISED bounds plus padding -- measuring that back would turn
            // every arrow into a rectangle a few pixels bigger than itself.
            let box = item.box;
            if (!box) {
                const element = this.elementFor(item);
                if (!element) continue;
                box = {
                    x_mm: this.toMm(parseFloat(element.style.left)),
                    y_mm: this.toMm(parseFloat(element.style.top)),
                    w_mm: this.toMm(parseFloat(element.style.width) || this.toPx(item.start.w_mm)),
                    h_mm: this.toMm(parseFloat(element.style.height) || this.toPx(item.start.h_mm)),
                };
            }
            if (item.kind === "panel") {
                // A rotation writes back only the angle, as for an annotation.
                moves.push({ panel_id: item.id, placement: gesture.kind === "rotate"
                    ? { ...item.start, rotation: item.rotation || 0 }
                    : { ...item.start, ...box } });
                if (gesture.kind === "resize") {
                    // A linked row shares a box. Only on a resize: sharing a
                    // POSITION would mean dragging one panel dragged them all
                    // onto each other, and the row could never be a row.
                    moves.push(...this._linkedSizeMoves(this.state.panel(item.id), box)
                        .filter((move) => !placed.has(move.panel_id)));
                }
            } else if (gesture.kind === "resize" && this.clearsAutofit(item, gesture)) {
                // Dragging the top or bottom edge of a text box is the user
                // saying how tall it should be, so it stops following its
                // contents. The gesture IS the opt-out -- a checkbox they had
                // to find first would make the drag do nothing.
                const reflow = this.reflowText(item.id, box, false);
                annotationOps.push({
                    op: "update_annotation", annotation_id: item.id,
                    changes: { geometry: box, style: { autofit: false },
                               ...(reflow ? { rich: reflow.rich } : {}) },
                });
            } else if (gesture.kind === "rotate") {
                // Only the angle: a rotation must not also write back the box,
                // or a preview transform read off the DOM would be committed as
                // a resize.
                annotationOps.push({
                    op: "update_annotation", annotation_id: item.id,
                    changes: { geometry: { rotation: item.rotation || 0 } },
                });
            } else {
                // A text box made narrower or wider re-breaks its lines -- the
                // break is stored, not recomputed at draw time -- and, while
                // its height follows its text, takes the new height too.
                const reflow = gesture.kind === "resize" ? this.reflowText(item.id, box, true) : null;
                annotationOps.push({
                    op: "update_annotation", annotation_id: item.id,
                    changes: reflow
                        ? { geometry: { ...box, ...(reflow.h_mm ? { h_mm: reflow.h_mm } : {}) },
                            rich: reflow.rich }
                        : { geometry: box },
                });
            }
        }
        const operations = moves.length ? [{ op: "move_panels", moves: moves }] : [];
        operations.push(...annotationOps);
        if (!operations.length) return;

        // One commit for the whole gesture: dragging five selected panels is
        // one thing the user did and must be one thing they can undo.
        this.state.commit(operations, (draft) => {
            for (const move of moves) {
                draft.panels[move.panel_id].placement = move.placement;
            }
            for (const op of annotationOps) {
                const annotation = draft.annotations[op.annotation_id];
                Object.assign(annotation.geometry, op.changes.geometry);
                if (op.changes.style) Object.assign(annotation.style, op.changes.style);
                if (op.changes.rich) {
                    annotation.rich = op.changes.rich;
                    annotation.text = FigureRichText.plainText(op.changes.rich);
                }
            }
        });
    }

    /**
     * A text box's lines re-broken for a new width, or null when `geometry`
     * does not change its width (or it is not text).
     *
     * Where a caption's lines break is decided once, by the browser, and
     * stored (`FigureRichText.rewrap`) -- so a box that changes width has to be
     * re-broken explicitly, or the words keep the old width's lines and run
     * out of the new box. `autofit` says whether the height follows; the
     * caller passes false when its own gesture has just switched that off.
     */
    reflowText(id, geometry, autofit) {
        const annotation = this.state.document.annotations[id];
        if (!annotation || annotation.type !== "text" || geometry.w_mm === undefined
                || Math.abs(geometry.w_mm - annotation.geometry.w_mm) < 1e-6) {
            return null;
        }
        const merged = { ...annotation, geometry: { ...annotation.geometry, ...geometry } };
        const rich = this.rewrapAnnotation(merged);
        const out = { rich: rich };
        if (autofit && annotation.style.autofit) {
            out.h_mm = FigureCanvas.textLayout({ ...merged, rich: rich }).block_h_mm;
        }
        return out;
    }

    elementFor(item) {
        // Kept on the gesture item: looked up once per drag rather than once
        // per object per frame.
        if (item.el && item.el.isConnected) return item.el;
        const selector = item.kind === "panel"
            ? `.fb-panel[data-panel-id="${FigureSchema.cssEscape(item.id)}"]`
            : `.fb-annotation[data-annotation-id="${FigureSchema.cssEscape(item.id)}"]`;
        const element = this.surfaceEl.querySelector(selector);
        if (this.gesture && this.gesture.items.includes(item)) item.el = element;
        return element;
    }

    // -- snapping --------------------------------------------------------

    /**
     * Nudge a move onto a nearby edge, centre or margin.
     *
     * The threshold is in screen pixels: a fixed millimetre threshold is
     * unusably sticky zoomed in and does nothing at all zoomed out.
     */
    snapMove(dx, dy) {
        const tolerance = this.toMm(FigureCanvas.SNAP_PIXELS);
        // Nothing but the moving objects changes during a drag, so the lines
        // are gathered once per gesture.
        const targets = this.gesture.targets || (this.gesture.targets = this.snapTargets());
        // Annotations both snap and are snapped to. They were neither, so a
        // caption could not be lined up with the panel above it by dragging --
        // which is the one alignment on a figure page that always matters.
        const moving = this.gesture.items;
        if (!moving.length) return { dx, dy };

        let bestX = { distance: tolerance, delta: dx, line: null };
        let bestY = { distance: tolerance, delta: dy, line: null };

        for (const item of moving) {
            const edgesX = [item.start.x_mm + dx,
                            item.start.x_mm + dx + item.start.w_mm / 2,
                            item.start.x_mm + dx + item.start.w_mm];
            const edgesY = [item.start.y_mm + dy,
                            item.start.y_mm + dy + item.start.h_mm / 2,
                            item.start.y_mm + dy + item.start.h_mm];
            for (const edge of edgesX) {
                for (const line of targets.x) {
                    const distance = Math.abs(edge - line);
                    if (distance < bestX.distance) {
                        bestX = { distance: distance, delta: dx + (line - edge), line: line };
                    }
                }
            }
            for (const edge of edgesY) {
                for (const line of targets.y) {
                    const distance = Math.abs(edge - line);
                    if (distance < bestY.distance) {
                        bestY = { distance: distance, delta: dy + (line - edge), line: line };
                    }
                }
            }
        }
        this.showGuides(bestX.line, bestY.line);
        return { dx: bestX.delta, dy: bestY.delta };
    }

    /**
     * Every line a move may snap onto.
     *
     * The page's own lines and every other panel's three are always here --
     * that is what "smart guides" means, and turning it off in the View menu
     * empties this rather than changing the signature, because `snapMove` is
     * pinned by a probe and the point of it is the arithmetic, not the source
     * of the candidates.
     */
    snapTargets() {
        const page = this.page;
        const moving = new Set(this.gesture.items.map((item) => item.id));
        const x = [];
        const y = [];

        if (this.snapping.guides) {
            x.push(0, page.size_mm.w / 2, page.size_mm.w,
                   page.margins_mm.left, page.size_mm.w - page.margins_mm.right);
            y.push(0, page.size_mm.h / 2, page.size_mm.h,
                   page.margins_mm.top, page.size_mm.h - page.margins_mm.bottom);
            for (const panel of FigureSchema.panelsOnPage(this.state.document, this.pageId)) {
                if (moving.has(panel.panel_id) || panel.hidden) continue;
                const place = panel.placement;
                x.push(place.x_mm, place.x_mm + place.w_mm / 2, place.x_mm + place.w_mm);
                y.push(place.y_mm, place.y_mm + place.h_mm / 2, place.y_mm + place.h_mm);
            }
            for (const annotation of Object.values(this.state.document.annotations)) {
                if (annotation.page_id !== this.pageId) continue;
                if (moving.has(annotation.annotation_id) || annotation.hidden) continue;
                // Normalised, because a line's w/h are legally negative: they
                // are an offset from its start point, not a box.
                const g = annotation.geometry;
                const left = g.x_mm + Math.min(0, g.w_mm);
                const top = g.y_mm + Math.min(0, g.h_mm);
                const width = Math.abs(g.w_mm);
                const height = Math.abs(g.h_mm);
                x.push(left, left + width / 2, left + width);
                y.push(top, top + height / 2, top + height);
            }
        }
        if (this.snapping.grid && this.snapping.gridMm > 0) {
            const step = this.snapping.gridMm;
            for (let value = 0; value <= page.size_mm.w + 1e-6; value += step) x.push(value);
            for (let value = 0; value <= page.size_mm.h + 1e-6; value += step) y.push(value);
        }
        return { x: x, y: y };
    }

    showGuides(lineX, lineY) {
        if (!this.guideEl) return;
        // Snapping and DRAWING the line it snapped to are two preferences:
        // a magnet nobody sees is still a magnet.
        if (this.snapping && this.snapping.showGuides === false) {
            lineX = null;
            lineY = null;
        }
        const parts = [];
        if (lineX !== null && lineX !== undefined) {
            parts.push(`<span class="fb-guide fb-guide-v" style="left:${this.toPx(lineX)}px"></span>`);
        }
        if (lineY !== null && lineY !== undefined) {
            parts.push(`<span class="fb-guide fb-guide-h" style="top:${this.toPx(lineY)}px"></span>`);
        }
        const markup = parts.join("");
        if (markup === this._guides) return;
        this._guides = markup;
        this.guideEl.innerHTML = markup;
    }

    showMarquee(box) {
        if (!this.guideEl) return;
        this._guides = null;
        this.guideEl.innerHTML = box
            ? `<span class="fb-marquee" style="left:${this.toPx(box.x)}px;top:${this.toPx(box.y)}px;
                   width:${this.toPx(box.w)}px;height:${this.toPx(box.h)}px"></span>`
            : "";
    }

    clearGuides() {
        this._guides = null;
        if (this.guideEl) this.guideEl.innerHTML = "";
    }

    // -- keyboard --------------------------------------------------------

    /**
     * The keyboard, on the sheet.
     *
     * Four keys, and the smallest set that makes the page operable at all:
     * arrows walk the objects, Enter and Space take one (Shift to add it to
     * what is already taken), Escape lets go. Everything past that -- nudging,
     * z-order, duplicate, delete -- already existed and already works, because
     * it acts on a selection and the only thing missing was a way to have one.
     *
     * The arrows keep their INCUMBENT meaning whenever something is selected:
     * with a selection they nudge, which is a half-millimetre move that a user
     * has been relying on since before this method existed. They only walk the
     * page when nothing is selected, which is exactly when nudging has nothing
     * to nudge. No gesture changes; one appears where there was none.
     */
    surfaceKeyDown(event) {
        // A mode owns the keyboard while it is armed -- drawing a shape and
        // editing its points both bind Escape and Enter to their own meanings,
        // and both are answered before this in the window handler below.
        if (this.shapeDrawing?.active || this.pointEditor?.active) return;
        const ids = Array.from(this.surfaceEl.querySelectorAll(
            "[data-panel-id], [data-annotation-id]"))
            .map((el) => el.dataset.panelId || el.dataset.annotationId);
        if (!ids.length) return;

        if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            this.select([this.focusId || ids[0]], event.shiftKey);
            this.focusObject(this.focusId);
            return;
        }
        if (event.key === "Escape" && this.selection.size) {
            event.preventDefault();
            this.select([], false);
            this.focusObject(this.focusId);
            return;
        }
        const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
        if (step === undefined) return;
        // With a selection standing a bare arrow NUDGES, which is what it has
        // always done and the only way to place an object precisely at a low
        // zoom. Held with the platform modifier it moves the cursor instead,
        // which is how a multi-select listbox is walked -- and without it there
        // would be no way to add a second object from the keyboard at all: the
        // cursor would be pinned to the first thing taken until Escape let go
        // of it.
        if (this.selection.size && !(event.ctrlKey || event.metaKey)) return;
        event.preventDefault();
        const at = ids.indexOf(this.focusId);
        this.focusId = ids[(((at < 0 ? 0 : at) + step) % ids.length + ids.length) % ids.length];
        this.describeObjects();
        this.focusObject(this.focusId);
    }

    keyDown(event) {
        // A <dialog> traps focus, not keystrokes: with the delete confirmation
        // up and its Cancel button focused, pressing Delete again arrived here
        // and asked the same question a second time. The tag guard below does
        // not catch it, because a BUTTON is not one of the tags it names.
        if (FigureConfirm.modalOpen) return;
        // `isContentEditable` is checked too: the text editor is a DIV, not a
        // TEXTAREA, so the tag list alone would let every canvas shortcut fire
        // while somebody is typing a caption.
        const active = document.activeElement;
        const typing = active
            && (["INPUT", "TEXTAREA", "SELECT"].includes(active.tagName)
                || active.isContentEditable);
        if (typing) return;
        // Widgets that walk with the arrow keys (the Layers rows, the custom
        // dropdowns that replaced <select>, anchor grids, menus) keep their
        // keys: an ArrowDown that moves focus down the Layers list must not
        // also nudge the selected panel, and a Backspace on a focused dropdown
        // must not delete the text box it belongs to. Delete on a Layers row
        // still deletes, as in every layers list.
        // The sheet itself is a listbox too (describeObjects), and is NOT one
        // of those widgets: with the keyboard on it or on an object in it --
        // where a click on a text box leaves it -- Delete deletes.
        // The arrows stay the sheet's own (surfaceKeyDown walks with them).
        const onSheet = Boolean(active && this.surfaceEl?.contains?.(active))
            && (event.key === "Delete" || event.key === "Backspace");
        if (active && active !== document.body && !onSheet && FigureCanvas.WIDGET_KEYS.has(event.key)) {
            const widget = active.closest?.(".fb-dd, .fb-choice-popover, .fb-menu, [role='listbox'], "
                + "[role='menu'], [role='radiogroup'], [role='tablist'], .fb-insp-seg, .fb-pg-seg, dialog");
            const row = active.closest?.(".fb-layers");
            if (widget || (row && event.key !== "Delete" && event.key !== "Backspace")) return;
        }

        // The two modes come before every shortcut below, and after the two
        // guards above. Order is the whole point: while a polygon is being
        // drawn Enter finishes it, and while Edit Points is open Delete removes
        // a node -- both of which mean something else on this canvas, and both
        // of which would do that other thing if this sat any lower.
        if (this.shapeDrawing?.keyDown(event)) return;
        if (this.pointEditor?.keyDown(event)) return;

        // The standard chords, bound here because this is what owns the
        // selection they act on. Undo and redo are the workspace's -- they are
        // the document's, not the page's.
        if (event.metaKey || event.ctrlKey) {
            // Z-order, keyed off `event.code` rather than `event.key`: with
            // Shift held, the bracket keys report "{" and "}" on a US layout
            // and something else again on most others, so the physical key is
            // the only stable name for them.
            const bracket = { BracketRight: "up", BracketLeft: "down" }[event.code];
            if (bracket && this.selection.size) {
                event.preventDefault();
                this.reorderZ(bracket === "up"
                    ? (event.shiftKey ? "front" : "forward")
                    : (event.shiftKey ? "back" : "backward"));
                return;
            }
            const chord = {
                c: () => this.copySelection(),
                v: () => this.paste(null),
                d: () => this.duplicateSelection(),
                a: () => this.selectAllOnPage(),
                g: () => (event.shiftKey ? this.ungroupSelection() : this.groupSelection()),
            }[event.key.toLowerCase()];
            if (!chord) return;
            // Cmd+A on an empty page is still "select everything", so the
            // empty-selection guard comes after the chords that do not need one.
            if (event.key.toLowerCase() !== "a" && event.key.toLowerCase() !== "v"
                    && !this.selection.size) {
                return;
            }
            event.preventDefault();
            chord();
            return;
        }
        if (!this.selection.size) return;

        if (event.key === "Delete" || event.key === "Backspace") {
            event.preventDefault();
            this.removeSelection();
            return;
        }
        const step = event.shiftKey ? FigureCanvas.NUDGE_COARSE_MM : FigureCanvas.NUDGE_MM;
        const deltas = {
            ArrowLeft: [-step, 0], ArrowRight: [step, 0],
            ArrowUp: [0, -step], ArrowDown: [0, step],
        }[event.key];
        if (!deltas) return;
        event.preventDefault();
        this.nudge(deltas[0], deltas[1]);
    }

    /**
     * Move the selection by a step.
     *
     * Annotations move too. They did not, and the filter to panels made the
     * arrow keys silently inert on a caption -- the commonest thing on a page
     * to want a half-millimetre nudge on, and the one object that had no way to
     * get one.
     */
    nudge(dx, dy) {
        const moves = this.selectedPanels()
            .filter((panel) => panel.placement && this.isEditable(panel.panel_id))
            .map((panel) => ({
                panel_id: panel.panel_id,
                placement: { ...panel.placement,
                             x_mm: panel.placement.x_mm + dx,
                             y_mm: panel.placement.y_mm + dy },
            }));
        const shifts = this.selectedAnnotations()
            .filter((annotation) => this.isEditable(annotation.annotation_id))
            .map((annotation) => ({
            op: "update_annotation", annotation_id: annotation.annotation_id,
            changes: { geometry: { x_mm: annotation.geometry.x_mm + dx,
                                   y_mm: annotation.geometry.y_mm + dy } },
        }));
        if (!moves.length && !shifts.length) return;
        // One batch, so a nudge of an image and its caption is one undo step
        // rather than two.
        const ops = moves.length ? [{ op: "move_panels", moves: moves }] : [];
        this.state.commit(ops.concat(shifts), (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const shift of shifts) {
                Object.assign(draft.annotations[shift.annotation_id].geometry,
                              shift.changes.geometry);
            }
        });
    }

    /**
     * Delete what is selected.
     *
     * A panel goes back to the TRAY rather than being destroyed: the captured
     * scene may be the only record of a view somebody spent an hour finding,
     * and Delete on a layout is a statement about the layout. Removing it for
     * good is done from the tray, where the thing being destroyed is what is
     * under the pointer.
     */
    removeSelection() {
        this.removeObjects(Array.from(this.selection));
    }

    /**
     * Take these objects off the page: panels to the tray, annotations
     * destroyed (see `removeSelection`). The panel's hover X calls this with
     * one id, which need not be selected; whatever else is selected stays so.
     * Each object leaves as a puff of smoke (`vanish`), drawn from a copy of
     * its element, so the document is committed at once and the animation
     * has nothing to wait for.
     */
    removeObjects(ids) {
        // A locked object stays where it is. A hidden one too: it cannot be
        // seen, so it cannot be what the user meant to delete.
        const doc = this.state.document;
        const panels = ids.map((id) => doc.panels[id])
            .filter((panel) => panel && panel.placement && this.isEditable(panel.panel_id));
        const annotationIds = ids
            .filter((id) => doc.annotations[id] && this.isEditable(id));

        const operations = [];
        if (panels.length) {
            operations.push({
                op: "move_panels",
                moves: panels.map((panel) => ({ panel_id: panel.panel_id, placement: null })),
            });
        }
        if (annotationIds.length) {
            operations.push({ op: "remove_annotations", annotation_ids: annotationIds });
        }
        if (!operations.length) return;
        // What leaves the page leaves its group too, in the same commit -- a
        // layout still holding two panels that are no longer on the page would
        // be a "2 x 2" folder over two images. Annotations are taken out by the
        // server's own remove; panels only change placement, so it is done here.
        const regroup = this.regroupWithout(panels.map((panel) => panel.panel_id));
        operations.push(...regroup.operations);

        const gone = panels.map((panel) => panel.panel_id).concat(annotationIds);
        // The smoke is for images only; text, shapes and lines just go.
        this.vanish(panels.map((panel) => panel.panel_id));
        const selectionChanged = gone.some((id) => this.selection.has(id));
        for (const id of gone) this.selection.delete(id);
        this.state.commit(operations, (draft) => {
            for (const panel of panels) draft.panels[panel.panel_id].placement = null;
            for (const id of annotationIds) delete draft.annotations[id];
            regroup.mutate(draft);
        });
        if (selectionChanged) this.onSelectionChange(Array.from(this.selection));
        if (panels.length) this.onRemoved(panels.map((panel) => panel.panel_id));
    }

    /**
     * The Lite badge's tooltip exit, on objects: a copy of each element is
     * left over the page and drifts up, spreading, blurring and fading
     * (`.fb-vanish` in the stylesheet). Drawn above the surface, which the
     * commit's render rewrites, and never hit-tested. Nothing to do under
     * reduced motion, or in a probe with no real elements.
     */
    vanish(ids) {
        const host = this.pageEl;
        if (!host || typeof host.appendChild !== "function"
                || typeof this.surfaceEl.querySelector !== "function") return;
        if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return;
        for (const id of ids) {
            const key = FigureSchema.cssEscape(id);
            const el = this.surfaceEl.querySelector(
                `[data-panel-id="${key}"], [data-annotation-id="${key}"]`);
            if (!el) continue;
            const ghost = el.cloneNode(true);
            ghost.classList.remove("is-selected");
            ghost.classList.add("fb-vanish");
            ghost.removeAttribute("data-panel-id");
            ghost.removeAttribute("data-annotation-id");
            ghost.removeAttribute("tabindex");
            ghost.removeAttribute("role");
            ghost.setAttribute("aria-hidden", "true");
            for (const extra of ghost.querySelectorAll(
                ".fb-handle, .fb-panel-remove, .fb-panel-badge")) extra.remove();
            host.appendChild(ghost);
            const done = () => ghost.remove();
            ghost.addEventListener("animationend", done, { once: true });
            setTimeout(done, 900);
        }
    }
    // -- duplicating, copying, grouping, stacking --------------------------

    /**
     * Copy the selection, offset a little, in ONE commit.
     *
     * The scene is deep-copied and the render revision is carried across
     * unchanged, which is what makes the copy show a picture immediately: its
     * preview is the original's bytes, uploaded under the new panel's id. A
     * copy whose preview had to be re-rendered would arrive as an empty frame
     * and stay that way until the user reopened it in the viewer.
     */
    duplicateSelection() {
        const made = this.copiesOf(this.selectedPanels(), this.selectedAnnotations(),
                                  FigureCanvas.PASTE_OFFSET_MM, FigureCanvas.PASTE_OFFSET_MM);
        this.commitCopies(made);
    }

    copySelection() {
        FigureClipboard.put(this.selectedPanels(), this.selectedAnnotations());
    }

    /** Paste at a point, or offset from where the originals were. */
    paste(point) {
        const held = FigureClipboard.take();
        if (!held.panels.length && !held.annotations.length) return;

        let dx = FigureCanvas.PASTE_OFFSET_MM;
        let dy = FigureCanvas.PASTE_OFFSET_MM;
        if (point) {
            const boxes = held.panels.map((panel) => panel.placement)
                .concat(held.annotations.map((annotation) => annotation.geometry))
                .filter(Boolean);
            if (boxes.length) {
                dx = point.x - Math.min(...boxes.map((box) => box.x_mm));
                dy = point.y - Math.min(...boxes.map((box) => box.y_mm));
            }
        }
        this.commitCopies(this.copiesOf(held.panels, held.annotations, dx, dy));
    }

    /**
     * New panels and annotations, offset, ready to commit.
     *
     * `pageId` is where the copies land, defaulting to the page being looked
     * at; page duplication passes the new page. A panel with no placement (one
     * sitting in the tray) keeps none -- duplicating a tray panel gives another
     * tray panel, not one that jumps onto whatever page happened to be open.
     */
    copiesOf(panels, annotations, dx, dy, pageId) {
        const page = pageId || this.pageId;
        const madePanels = panels.map((panel) => {
            const copy = JSON.parse(JSON.stringify(panel));
            copy.panel_id = FigureSchema.newPanelId();
            // Never a member of the original's link group: a duplicate is a new
            // panel that happens to look the same, and joining the row would
            // make resizing the original resize it too.
            copy.link_group = null;
            copy.derived_from = { panel_id: panel.panel_id, operation: "duplicate", layer: "" };
            if (copy.placement) {
                copy.placement = { ...copy.placement, page_id: page,
                                   x_mm: copy.placement.x_mm + dx,
                                   y_mm: copy.placement.y_mm + dy };
            }
            return { copy: copy, from: panel };
        });
        const madeAnnotations = annotations.map((annotation) => {
            const copy = JSON.parse(JSON.stringify(annotation));
            copy.annotation_id = FigureSchema.newAnnotationId();
            copy.page_id = page;
            copy.geometry = { ...copy.geometry,
                              x_mm: copy.geometry.x_mm + dx, y_mm: copy.geometry.y_mm + dy };
            return copy;
        });
        return { panels: madePanels, annotations: madeAnnotations };
    }

    /**
     * Store a set of copies and give each one the original's preview.
     *
     * `options.select` is false when the copies are not on the page being
     * looked at -- duplicating a tray panel, or a whole page -- because
     * selecting something the user cannot see puts a context bar on screen
     * pointing at nothing. `options.operations` lets a caller put the copies
     * inside a larger batch, which is how page duplication stays one undo step.
     */
    commitCopies(made, options) {
        const flags = options || {};
        if (!made.panels.length && !made.annotations.length) return Promise.resolve(false);
        let z = this.nextZ();
        if (flags.select !== false && FigureSchema.sharedStack(this.state.document)) {
            // On one stack the copies go on top together, keeping the order
            // they had among themselves: a shape that sat under an image is
            // pasted under its copy too.
            const placed = made.panels.filter((entry) => entry.copy.placement)
                .map((entry) => ({ z: entry.copy.placement.z, set: (v) => { entry.copy.placement.z = v; } }))
                .concat(made.annotations.map((a) => ({ z: a.z, set: (v) => { a.z = v; } })));
            placed.sort((a, b) => a.z - b.z).forEach((item) => item.set(z++));
        } else {
            for (const entry of made.panels) {
                if (entry.copy.placement && flags.select !== false) entry.copy.placement.z = z++;
            }
        }
        const operations = (flags.operations || []).slice();
        operations.push(...made.panels.map((entry) => ({ op: "add_panel", panel: entry.copy })));
        operations.push(...made.annotations.map((a) => ({ op: "add_annotation", annotation: a })));

        const stored = this.state.commit(operations, (draft) => {
            if (typeof flags.mutate === "function") flags.mutate(draft);
            for (const entry of made.panels) draft.panels[entry.copy.panel_id] = entry.copy;
            for (const a of made.annotations) draft.annotations[a.annotation_id] = a;
        }).then((ok) => {
            if (ok) this.copyPreviews(made.panels);
            return ok;
        });

        if (flags.select !== false) {
            this.select(made.panels.map((entry) => entry.copy.panel_id)
                .concat(made.annotations.map((a) => a.annotation_id)), false);
        }
        return stored;
    }

    /**
     * Give each copy the original's preview bytes.
     *
     * After the document commit, not before: a preview uploaded for a panel the
     * server has not accepted yet is a file with no owner. Failures are silent
     * on purpose -- the copy is already real, and an empty frame is a smaller
     * problem than an error about a raster.
     */
    async copyPreviews(entries) {
        for (const entry of entries) {
            const source = this.state.source(entry.from.source_id);
            // An imported asset is drawn straight from the figure's own
            // directory, so the copy already has its picture.
            if (source && source.kind === "imported_asset") continue;
            try {
                const response = await fetch(this.api.previewUrl(
                    this.figureId, entry.from.panel_id, entry.from.render_revision));
                if (!response.ok) continue;
                const blob = await response.blob();
                await this.api.putPreview(this.figureId, entry.copy.panel_id,
                                          entry.copy.render_revision, blob, {});
            } catch (error) {
                /* see the docstring */
            }
        }
        this.render();
    }

    groupSelection() {
        const ids = Array.from(this.selection);
        if (ids.length < 2) return;
        // Already grouped members are dissolved into the new group rather than
        // refused: selecting a group plus one more thing and pressing Cmd+G
        // plainly means "all of these".
        const dissolve = new Set();
        for (const id of ids) {
            const group = this.groupFor(id);
            if (group) dissolve.add(group.group_id);
        }
        const groupId = FigureSchema.newGroupId();
        const group = { group_id: groupId, member_ids: ids };
        const operations = Array.from(dissolve)
            .map((id) => ({ op: "ungroup_items", group_id: id }));
        operations.push({ op: "group_items", group: group });

        this.state.commit(operations, (draft) => {
            for (const id of dissolve) delete draft.groups[id];
            draft.groups[groupId] = group;
        });
    }

    ungroupSelection() {
        const ids = new Set();
        for (const id of this.selection) {
            const group = this.groupFor(id);
            if (group) ids.add(group.group_id);
        }
        if (!ids.size) return;
        this.state.commit(
            Array.from(ids).map((id) => ({ op: "ungroup_items", group_id: id })),
            (draft) => { for (const id of ids) delete draft.groups[id]; });
    }

    /**
     * Move the selection through the z-order.
     *
     * Four commands, not two. "To the front" and "one place forward" are
     * different intents, and a stack of overlapping panels is exactly where the
     * second is the only one that gets you where you meant to go -- with only
     * the two absolute commands, putting a panel between two others meant
     * fronting it and then fronting each of the ones that had to end up over it.
     *
     * Written as absolute z values rather than as +1/-1, because "bring to
     * front" past a panel already at the front has to be a no-op rather than a
     * number that climbs for ever.
     */
    reorderZ(command) {
        // One stack for both kinds (FigureSchema.stackOnPage): "Bring to
        // front" on a panel puts it above a shape it overlaps, and the other
        // way round. A figure still on the old split stack is converted by
        // the commit, keeping everything else where it draws.
        const chosen = new Set(this.selectedPanels().filter((panel) => panel.placement)
            .map((panel) => panel.panel_id)
            .concat(this.selectedAnnotations().map((annotation) => annotation.annotation_id)));
        if (!chosen.size) return;
        const ordered = FigureCanvas.reordered(
            FigureSchema.stackOnPage(this.state.document, this.pageId),
            chosen, command, (entry) => entry.id);
        if (ordered) this.commitStack(ordered);
    }

    /**
     * Commit a new back-to-front order for the page being looked at, as ONE
     * undo step. `backToFront` is entries of `FigureSchema.stackOnPage`.
     *
     * Renumbers `z` from 0 across both kinds. A figure on the old split stack
     * (every annotation above every panel) moves to the shared one here, and
     * every other page is renumbered from the order it already draws in, so
     * nothing there changes on screen. False when nothing would change.
     */
    commitStack(backToFront) {
        const doc = this.state.document;
        const convert = !FigureSchema.sharedStack(doc);
        const current = FigureSchema.stackOnPage(doc, this.pageId);
        if (current.map((entry) => entry.id).join() === backToFront.map((entry) => entry.id).join()) {
            return false;
        }
        const orders = [backToFront];
        if (convert) {
            for (const page of doc.pages || []) {
                if (page.page_id !== this.pageId) orders.push(FigureSchema.stackOnPage(doc, page.page_id));
            }
        }
        const moves = [];
        const shifts = [];
        for (const list of orders) {
            list.forEach((entry, index) => {
                if (entry.kind === "panel") {
                    const panel = this.state.panel(entry.id);
                    if (panel && panel.placement && panel.placement.z !== index) {
                        moves.push({ panel_id: entry.id, placement: { ...panel.placement, z: index } });
                    }
                } else {
                    const annotation = doc.annotations[entry.id];
                    if (annotation && annotation.z !== index) {
                        shifts.push({ op: "update_annotation", annotation_id: entry.id, changes: { z: index } });
                    }
                }
            });
        }
        const ops = convert ? [{ op: "set_meta", changes: { settings: { stack: "shared" } } }] : [];
        if (moves.length) ops.push({ op: "move_panels", moves: moves });
        ops.push(...shifts);
        if (!ops.length) return false;
        this.state.commit(ops, (draft) => {
            if (convert) draft.settings = { ...draft.settings, stack: "shared" };
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const shift of shifts) draft.annotations[shift.annotation_id].z = shift.changes.z;
        });
        return true;
    }

    /**
     * `ordered` with the chosen members moved as `command` asks, or null when
     * there is nothing for the command to do.
     *
     * `ordered` runs back to front. Pure and static, which is the point: this
     * is the only part of z-ordering that is arithmetic rather than DOM, and it
     * is the part that is easy to get subtly wrong.
     *
     * A multiple selection moves as a BLOCK. Stepping each member on its own
     * reverses a pair of adjacent objects on the second press -- the classic
     * bug in every "send backward" written as a loop over the selection -- and
     * it also lets a selection come apart across a gap it should have jumped.
     */
    static reordered(ordered, chosen, command, idOf) {
        const picked = ordered.filter((item) => chosen.has(idOf(item)));
        const rest = ordered.filter((item) => !chosen.has(idOf(item)));
        if (!picked.length || !rest.length) return null;
        if (command === "front") return rest.concat(picked);
        if (command === "back") return picked.concat(rest);

        const forward = command === "forward";
        // The edge of the block on the side it is moving towards, gaps in the
        // selection included -- so a split selection jumps whatever sits
        // between its two halves rather than closing up around it.
        const edge = forward
            ? ordered.length - 1 - [...ordered].reverse()
                .findIndex((item) => chosen.has(idOf(item)))
            : ordered.findIndex((item) => chosen.has(idOf(item)));
        const neighbour = ordered[edge + (forward ? 1 : -1)];
        if (!neighbour) return null;

        const out = rest.slice();
        out.splice(out.indexOf(neighbour) + (forward ? 1 : 0), 0, ...picked);
        return out;
    }

    // -- the Layers list's own edits ----------------------------------------

    /**
     * Rename, hide or lock objects, as ONE commit.
     *
     * `changes` is any of {name, hidden, locked}. A panel takes them through
     * `update_panel` and an annotation through `update_annotation`; both are
     * top-level keys there (`schema.normalize_layer_fields`), so a shallow merge
     * is all either needs. Hiding or locking lets go of what it hid or locked:
     * a selection the pointer can no longer touch is a selection the arrow keys
     * and Delete would silently skip.
     */
    setLayerFields(ids, changes) {
        const operations = [];
        for (const id of ids) {
            if (this.state.panel(id)) {
                operations.push({ op: "update_panel", panel_id: id, changes: { ...changes } });
            } else if (this.state.document.annotations[id]) {
                operations.push({ op: "update_annotation", annotation_id: id,
                                  changes: { ...changes } });
            }
        }
        if (!operations.length) return;
        this.state.commit(operations, (draft) => {
            for (const id of ids) {
                const object = draft.panels[id] || draft.annotations[id];
                if (object) Object.assign(object, changes);
            }
        });
        if (changes.hidden || changes.locked) {
            const kept = Array.from(this.selection).filter((id) => !ids.includes(id));
            if (kept.length !== this.selection.size) this.select(kept, false, true);
        }
    }

    /**
     * The operations that take `ids` out of their visual groups: each group
     * they were in is rebuilt from the members that remain, or dissolved below
     * two. A layout keeps its record only while the remaining panels still fill
     * its preset; otherwise it becomes a plain group, which is the honest name
     * for what is left. Returned rather than committed, so it rides in the
     * caller's commit.
     */
    regroupWithout(ids) {
        const leaving = new Set(ids);
        const operations = [];
        const rebuilt = [];
        for (const group of Object.values(this.state.document.groups || {})) {
            if (!group.member_ids.some((id) => leaving.has(id))) continue;
            const kept = group.member_ids.filter((id) => !leaving.has(id));
            operations.push({ op: "ungroup_items", group_id: group.group_id });
            if (kept.length < 2) {
                rebuilt.push({ remove: group.group_id });
                continue;
            }
            const preset = group.layout ? FigureLayouts.byId(group.layout.preset) : null;
            const next = { ...group, member_ids: kept,
                           layout: preset && FigureLayouts.fits(preset, kept.length) ? group.layout : null };
            operations.push({ op: "group_items", group: next });
            rebuilt.push({ remove: group.group_id, add: next });
        }
        return {
            operations: operations,
            mutate: (draft) => {
                for (const change of rebuilt) {
                    delete draft.groups[change.remove];
                    if (change.add) draft.groups[change.add.group_id] = change.add;
                }
            },
        };
    }

    /** A group's name or layout record, as one commit. */
    updateGroup(groupId, changes) {
        const group = this.state.document.groups?.[groupId];
        if (!group) return;
        this.state.commit([{ op: "update_group", group_id: groupId, changes: changes }],
            (draft) => { Object.assign(draft.groups[groupId], changes); });
    }

    /**
     * Restack the page from the Layers list's order.
     *
     * `frontToBack` is object ids on the page in the order the list now shows
     * them. Panels and annotations share one stack, so dragging an image above
     * a shape in the list puts it above the shape on the page and in the
     * export. Anything on the page the list left out stays at the back.
     */
    restack(frontToBack) {
        const stack = FigureSchema.stackOnPage(this.state.document, this.pageId);
        const byId = new Map(stack.map((entry) => [entry.id, entry]));
        const listed = frontToBack.filter((id) => byId.has(id)).reverse().map((id) => byId.get(id));
        const named = new Set(listed.map((entry) => entry.id));
        this.commitStack(stack.filter((entry) => !named.has(entry.id)).concat(listed));
    }

    // -- layouts -------------------------------------------------------------

    /** The visual group these exact panels make up, if there is one. */
    groupOfExactly(ids) {
        const wanted = new Set(ids);
        for (const group of Object.values(this.state.document.groups || {})) {
            if (group.member_ids.length === wanted.size
                    && group.member_ids.every((id) => wanted.has(id))) {
                return group;
            }
        }
        return null;
    }

    /**
     * Lay `panelIds` out in a preset, and keep them as an editable layout.
     *
     * The panels become one group carrying a `layout` record -- the preset,
     * both gaps and fit/fill -- in member order, which is the cells' reading
     * order. Asking again with different settings (`relayout`) re-runs the same
     * arithmetic on the same members, so changing the gap, the preset or the
     * order later is one gesture each. The geometry is ordinary placement: the
     * panels can still be dragged, and Detach clears the record and nothing else.
     *
     * Where it goes: across the width the panels cover now, from the top of
     * where they are -- so a layout lands where its panels were, and one the
     * user has made narrower stays narrower when only its gap changes. The
     * page's printable width instead when they were bunched into less than
     * 40% of it, or when asked (`options.fullWidth`). Either way it is shrunk,
     * gaps kept, to stop at the bottom margin.
     *
     * `options.order` is the member order to use; by default an existing
     * layout keeps its own and a new one takes reading order (rows, then
     * columns), which is the order A, B, C will run in. `options.label` turns
     * on automatic letters for every member.
     *
     * One commit: the moves, the grouping and the letters undo together.
     */
    applyLayout(panelIds, layout, options = {}) {
        const page = this.page;
        const preset = FigureLayouts.byId(layout.preset);
        if (!page || !preset) return null;
        const placed = panelIds.map((id) => this.state.panel(id))
            .filter((panel) => panel && panel.placement);
        // A locked panel is never moved, so a layout holding one cannot be
        // arranged. Said, rather than arranging the rest round it: that used
        // to throw the locked panel out of its own layout and stack the others
        // into its cell.
        if (placed.some((panel) => panel.locked)) {
            this.onNotice("Unlock the locked images first: a layout moves every image in it.");
            return null;
        }
        const panels = placed;
        if (!FigureLayouts.fits(preset, panels.length)) return null;

        const existing = this.groupOfExactly(panels.map((panel) => panel.panel_id));
        let ordered;
        if (options.order) {
            ordered = options.order.map((id) => this.state.panel(id)).filter(Boolean);
        } else if (existing && existing.layout) {
            ordered = existing.member_ids.map((id) => this.state.panel(id)).filter(Boolean);
        } else {
            ordered = panels.slice().sort((a, b) => (a.placement.y_mm - b.placement.y_mm)
                || (a.placement.x_mm - b.placement.x_mm));
        }

        const margins = page.margins_mm;
        const union = FigureCanvas.unionBox(ordered.map((panel) => panel.placement));
        const contentW = page.size_mm.w - margins.left - margins.right;
        // The width the panels already cover, so a layout lands where they
        // were rather than spreading over whatever is beside them -- unless
        // they were bunched into a sliver, or the user asked for the page.
        const ownWidth = union.w_mm >= contentW * 0.4 && !options.fullWidth;
        const box = ownWidth
            ? { x: Math.max(margins.left, union.x_mm),
                w: Math.min(union.w_mm, page.size_mm.w - margins.right - Math.max(margins.left, union.x_mm)) }
            : { x: margins.left, w: contentW };
        box.y = Math.max(margins.top, union.y_mm);
        box.maxH = Math.max(10, page.size_mm.h - margins.bottom - box.y);

        // Cells take the first panel's own proportions -- the shape of its
        // FIELD, not of the box it happens to be in now.
        const aspectOf = (panel) => FigureSchema.frameAspect(panel.scene.viewport);
        const cells = FigureLayouts.cells(preset, box, layout.gap_x_mm, layout.gap_y_mm,
                                          aspectOf(ordered[0]));
        const moves = ordered.map((panel, index) => ({
            panel_id: panel.panel_id,
            placement: { ...panel.placement,
                         ...FigureLayouts.place(cells[index], aspectOf(panel), layout.fit) },
        }));

        const record = { preset: preset.id, gap_x_mm: layout.gap_x_mm,
                         gap_y_mm: layout.gap_y_mm, fit: layout.fit || "fit" };
        const memberIds = ordered.map((panel) => panel.panel_id);
        const operations = [{ op: "move_panels", moves: moves }];
        let groupId;
        const dissolve = [];
        if (existing) {
            groupId = existing.group_id;
            operations.push({ op: "update_group", group_id: groupId,
                              changes: { layout: record, member_ids: memberIds } });
        } else {
            // A member already in some other group leaves it: the layout is now
            // what holds it, and a panel belongs to one group at a time.
            for (const id of memberIds) {
                const group = this.groupFor(id);
                if (group && !dissolve.includes(group.group_id)) dissolve.push(group.group_id);
            }
            dissolve.forEach((id) => operations.push({ op: "ungroup_items", group_id: id }));
            groupId = FigureSchema.newGroupId();
            operations.push({ op: "group_items", group: {
                group_id: groupId, member_ids: memberIds, name: "", layout: record } });
        }
        // Only shows letters that were hidden. A letter the user typed stays
        // as typed: a layout is an arrangement, not a renaming.
        const labelled = options.label ? ordered.filter((panel) => !panel.label.visible) : [];
        labelled.forEach((panel) => operations.push({
            op: "update_panel", panel_id: panel.panel_id,
            changes: { label: { ...panel.label, visible: true } } }));

        this.state.commit(operations, (draft) => {
            draft.groups = draft.groups || {};
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const id of dissolve) delete draft.groups[id];
            if (existing) {
                Object.assign(draft.groups[groupId], { layout: record, member_ids: memberIds });
            } else {
                draft.groups[groupId] = { group_id: groupId, member_ids: memberIds,
                                          name: "", layout: record };
            }
            for (const panel of labelled) {
                draft.panels[panel.panel_id].label = { ...panel.label, visible: true };
            }
        });
        return groupId;
    }

    /** Re-run a layout group's arrangement with some of its settings changed. */
    relayout(groupId, changes, options = {}) {
        const group = this.state.document.groups?.[groupId];
        if (!group || !group.layout) return null;
        return this.applyLayout(group.member_ids, { ...group.layout, ...changes }, options);
    }

    /** Keep the panels where they are and forget that they were a layout. */
    detachLayout(groupId) {
        this.updateGroup(groupId, { layout: null });
    }

    // -- the whole page's content ---------------------------------------------

    /** Every visible object on the page, as {kind, id, box}. Lines included:
     *  fitting and centring move a whole page's content as one block, so a
     *  vector's direction is never in question. */
    pageItems() {
        const items = [];
        // Locked objects stay where they are, as for every arrange command
        // (schema.normalize_layer_fields).
        for (const panel of FigureSchema.panelsOnPage(this.state.document, this.pageId)) {
            if (!panel.hidden && !panel.locked) items.push({ kind: "panel", id: panel.panel_id, box: { ...panel.placement } });
        }
        for (const annotation of Object.values(this.state.document.annotations)) {
            if (annotation.page_id !== this.pageId || annotation.hidden || annotation.locked) continue;
            items.push({ kind: "annotation", id: annotation.annotation_id,
                         box: { ...annotation.geometry } });
        }
        return items;
    }

    /**
     * Scale and move everything on the page to fill the space inside its
     * margins, as one block.
     *
     * Uniform scale, about the block's top-left, so every relationship on the
     * page -- gaps, alignments, proportions -- survives. A panel's scale bar is
     * a fraction of the panel and its caption a physical length, so both stay
     * true. Text keeps its point size and only moves: a caption that grew with
     * the panels would be a typographic change nobody asked for. Never run
     * automatically -- empty space on a page is not a mistake.
     */
    fitContentToPage() { this.reflowContent(true); }

    /** Move everything on the page so the block sits centred inside the margins. */
    centerContent() { this.reflowContent(false); }

    reflowContent(scaleToFit) {
        const page = this.page;
        const items = this.pageItems();
        if (!page || !items.length) return;
        const union = FigureCanvas.unionBox(items.map((item) => item.box));
        const m = page.margins_mm;
        const roomW = page.size_mm.w - m.left - m.right;
        const roomH = page.size_mm.h - m.top - m.bottom;
        const k = scaleToFit ? Math.min(roomW / union.w_mm, roomH / union.h_mm) : 1;
        if (!(k > 0) || !Number.isFinite(k)) return;
        const left = m.left + (roomW - union.w_mm * k) / 2;
        const top = scaleToFit ? m.top : m.top + (roomH - union.h_mm * k) / 2;
        const moves = [];
        const operations = [];
        for (const item of items) {
            const box = item.box;
            const x = left + (box.x_mm - union.x_mm) * k;
            const y = top + (box.y_mm - union.y_mm) * k;
            if (item.kind === "panel") {
                moves.push({ panel_id: item.id, placement: { ...box, x_mm: x, y_mm: y,
                    w_mm: box.w_mm * k, h_mm: box.h_mm * k } });
                continue;
            }
            const annotation = this.state.document.annotations[item.id];
            const scaled = annotation.type === "text"
                ? { x_mm: x, y_mm: y }
                : { x_mm: x, y_mm: y, w_mm: box.w_mm * k, h_mm: box.h_mm * k };
            operations.push({ op: "update_annotation", annotation_id: item.id,
                              changes: { geometry: scaled } });
        }
        if (moves.length) operations.unshift({ op: "move_panels", moves: moves });
        this.state.commit(operations, (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const op of operations) {
                if (op.op !== "update_annotation") continue;
                Object.assign(draft.annotations[op.annotation_id].geometry, op.changes.geometry);
            }
        });
    }

    /**
     * Put a panel back to its field's own proportions, keeping its width and
     * its middle -- the inverse of anything that cropped it by its shape. The
     * panel shows its whole captured field again.
     */
    resetPanelShape(panelIds) {
        const moves = [];
        for (const id of panelIds) {
            const panel = this.state.panel(id);
            if (!panel || !panel.placement || panel.locked) continue;
            const aspect = FigureSchema.frameAspect(panel.scene.viewport);
            const place = panel.placement;
            const h = place.w_mm / aspect;
            if (Math.abs(h - place.h_mm) < 1e-3) continue;
            moves.push({ panel_id: id, placement: { ...place, h_mm: h,
                         y_mm: place.y_mm + (place.h_mm - h) / 2 } });
        }
        if (!moves.length) return;
        this.state.commit([{ op: "move_panels", moves: moves }], (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
        });
    }

    /** One object's box from the inspector's number fields, as one commit.
     *  `box` holds any of x_mm, y_mm, w_mm, h_mm (and rotation, for an
     *  annotation). */
    setBox(id, box) {
        const panel = this.state.panel(id);
        if (panel && panel.placement) {
            const placement = { ...panel.placement, ...box };
            placement.w_mm = Math.max(1, placement.w_mm);
            placement.h_mm = Math.max(1, placement.h_mm);
            this.state.commit([{ op: "move_panels", moves: [{ panel_id: id, placement: placement }] }],
                (draft) => { draft.panels[id].placement = placement; });
            return;
        }
        const annotation = this.state.document.annotations[id];
        if (!annotation) return;
        const reflow = this.reflowText(id, box, true);
        const geometry = { ...box, ...(reflow && reflow.h_mm ? { h_mm: reflow.h_mm } : {}) };
        const changes = reflow ? { geometry: geometry, rich: reflow.rich } : { geometry: geometry };
        this.state.commit([{ op: "update_annotation", annotation_id: id, changes: changes }],
            (draft) => {
                Object.assign(draft.annotations[id].geometry, geometry);
                if (reflow) {
                    draft.annotations[id].rich = reflow.rich;
                    draft.annotations[id].text = FigureRichText.plainText(reflow.rich);
                }
            });
    }

    // -- layout commands -------------------------------------------------

    /**
     * Align, distribute or equalise the selection.
     *
     * Everything compiles to ONE commit, so each command is one undo step --
     * the same rule the drag follows, for the same reason.
     *
     * ANNOTATIONS TOO. This read `selectedPanels()` and nothing else, so
     * selecting two captions and pressing Align left ran the whole arithmetic
     * over an empty list and returned without touching either of them -- a menu
     * with six live rows in it, none of which did anything. It is the same bug
     * `reorderZ` and `nudge` had, in the last place it was left.
     *
     * A caption's rectangle is its `geometry` and a panel's is its `placement`;
     * they hold the same four numbers under the same names, which is what makes
     * one list of boxes possible at all. What differs is the fifth key -- a
     * panel carries `z` and an annotation carries `rotation` -- so each box is
     * spread from its own object and handed back to it whole.
     *
     * Lines and arrows are left out, by `arrangeItems` rather than here. See
     * FigureSelection.describe: their `w_mm`/`h_mm` are a vector, and "same
     * width" on one would reverse its direction rather than resize it.
     */
    arrange(command) {
        // Flip comes first, ahead of the guard: it is the one command in this
        // vocabulary that means something for a SINGLE object, because what it
        // reverses is that object's own handedness rather than the order of
        // several.
        if (command === "flip_h" || command === "flip_v") {
            this.flip(command === "flip_h");
            return;
        }
        const items = this.arrangeItems();
        if (items.length < 2) return;
        const boxes = items.map((item) => ({ ...item.box }));

        const left = Math.min(...boxes.map((b) => b.x_mm));
        const right = Math.max(...boxes.map((b) => b.x_mm + b.w_mm));
        const top = Math.min(...boxes.map((b) => b.y_mm));
        const bottom = Math.max(...boxes.map((b) => b.y_mm + b.h_mm));

        if (command === "left") boxes.forEach((b) => { b.x_mm = left; });
        else if (command === "right") boxes.forEach((b) => { b.x_mm = right - b.w_mm; });
        else if (command === "center") boxes.forEach((b) => { b.x_mm = (left + right - b.w_mm) / 2; });
        else if (command === "top") boxes.forEach((b) => { b.y_mm = top; });
        else if (command === "bottom") boxes.forEach((b) => { b.y_mm = bottom - b.h_mm; });
        else if (command === "middle") boxes.forEach((b) => { b.y_mm = (top + bottom - b.h_mm) / 2; });
        else if (command === "same_width") boxes.forEach((b) => { b.w_mm = boxes[0].w_mm; });
        else if (command === "same_height") boxes.forEach((b) => { b.h_mm = boxes[0].h_mm; });
        else if (command === "same_size") {
            boxes.forEach((b) => { b.w_mm = boxes[0].w_mm; b.h_mm = boxes[0].h_mm; });
        } else if (command === "distribute_h") this.distribute(boxes, "x_mm", "w_mm", left, right);
        else if (command === "distribute_v") this.distribute(boxes, "y_mm", "h_mm", top, bottom);
        else if (command === "row") this.pack(boxes, "row");
        else if (command === "column") this.pack(boxes, "column");
        else if (command === "grid") this.pack(boxes, "grid");
        else return;

        this.commitBoxes(items, boxes);
    }

    /**
     * The selection as one list of rectangles, whatever kind each object is.
     *
     * In selection order rather than in page order, because `same_width` and
     * friends take their answer from `boxes[0]` -- so "the first one I picked"
     * is the one the others match, which is the only reading of it a user can
     * predict.
     */
    arrangeItems() {
        const items = [];
        for (const id of this.selection) {
            if (!this.isEditable(id)) continue;
            const panel = this.state.panel(id);
            if (panel && panel.placement) {
                items.push({ kind: "panel", id: id, box: { ...panel.placement } });
                continue;
            }
            const annotation = this.state.document.annotations[id];
            if (annotation && !FigureCanvas.isStrokeType(annotation.type)) {
                items.push({ kind: "annotation", id: id,
                             box: { ...annotation.geometry } });
            }
        }
        return items;
    }

    /**
     * Space the selection by a GIVEN gap along one axis: left to right (or top
     * to bottom) from where the first one is, each the gap after the one
     * before. The inspector's Gap fields; one commit.
     */
    spaceBy(axis, gapMm) {
        const items = this.arrangeItems();
        if (items.length < 2 || !(gapMm >= 0)) return;
        const key = axis === "x" ? "x_mm" : "y_mm";
        const size = axis === "x" ? "w_mm" : "h_mm";
        const boxes = items.map((item) => ({ ...item.box }));
        const order = boxes.map((box, index) => index).sort((a, b) => boxes[a][key] - boxes[b][key]);
        let cursor = boxes[order[0]][key];
        for (const index of order) {
            boxes[index][key] = cursor;
            cursor += boxes[index][size] + gapMm;
        }
        this.commitBoxes(items, boxes);
    }

    /** The gap between the selection's neighbours along an axis, when they
     *  are all the same -- what the Gap field shows -- else null. */
    currentGap(axis) {
        const boxes = this.arrangeItems().map((item) => item.box);
        if (boxes.length < 2) return null;
        const key = axis === "x" ? "x_mm" : "y_mm";
        const size = axis === "x" ? "w_mm" : "h_mm";
        boxes.sort((a, b) => a[key] - b[key]);
        const gaps = boxes.slice(1).map((box, i) => box[key] - (boxes[i][key] + boxes[i][size]));
        return gaps.every((gap) => Math.abs(gap - gaps[0]) < 0.05) && gaps[0] >= -0.05 ? gaps[0] : null;
    }

    /** Equal GAPS, not equal centres. Equal centres leaves visibly uneven space
     *  the moment the panels are not all the same size, which for a figure of
     *  mixed crops is most of the time. */
    distribute(boxes, axis, size, low, high) {
        const ordered = boxes.slice().sort((a, b) => a[axis] - b[axis]);
        const total = ordered.reduce((sum, box) => sum + box[size], 0);
        const gap = (high - low - total) / (ordered.length - 1);
        let cursor = low;
        for (const box of ordered) {
            box[axis] = cursor;
            cursor += box[size] + gap;
        }
    }

    /** Row, column or smart grid, inside the bounding box of the selection and
     *  using the document's gutter. The result is ordinary geometry the user can
     *  then drag -- an arrangement, not a layout mode that has to be maintained. */
    pack(boxes, shape) {
        const gutter = this.state.document.settings.style.gutter_mm;
        const left = Math.min(...boxes.map((b) => b.x_mm));
        const top = Math.min(...boxes.map((b) => b.y_mm));
        const columns = shape === "row" ? boxes.length
            : shape === "column" ? 1
            : Math.max(1, Math.round(Math.sqrt(boxes.length)));

        const width = Math.max(...boxes.map((b) => b.w_mm));
        const height = Math.max(...boxes.map((b) => b.h_mm));
        boxes.forEach((box, index) => {
            box.x_mm = left + (index % columns) * (width + gutter);
            box.y_mm = top + Math.floor(index / columns) * (height + gutter);
            box.w_mm = width;
            box.h_mm = height;
        });
    }

    /**
     * Put the arranged boxes back, panels and annotations together, as ONE
     * commit.
     *
     * One commit and not two: aligning a caption to a panel is a single thing
     * the user did, and two commits would be two presses of Ctrl+Z to undo it,
     * with the figure sitting in a half-aligned state in between. The operation
     * vocabulary already batches panels; the annotations ride along in the same
     * list, which is what `splitComposite` does with panels and links.
     */
    commitBoxes(items, boxes) {
        const moves = [];
        const operations = [];
        items.forEach((item, index) => {
            if (item.kind === "panel") {
                moves.push({ panel_id: item.id, placement: boxes[index] });
                return;
            }
            operations.push({ op: "update_annotation", annotation_id: item.id,
                              changes: { geometry: boxes[index] } });
        });
        if (moves.length) operations.unshift({ op: "move_panels", moves: moves });
        if (!operations.length) return;

        this.state.commit(operations, (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const operation of operations) {
                if (operation.op !== "update_annotation") continue;
                draft.annotations[operation.annotation_id].geometry =
                    operation.changes.geometry;
            }
        });
    }
    // -- flipping ---------------------------------------------------------

    /**
     * Mirror the selection, left-to-right or top-to-bottom.
     *
     * The axis is the middle of what is selected. For one object that is its
     * own middle, so its box lands exactly where it was and only its CONTENTS
     * turn over; for several it is the middle of the group, so the arrangement
     * is mirrored as well as each member -- which is the reading every design
     * tool uses and the only one where flipping twice is the identity.
     *
     * What "contents turn over" means depends on what the object is, and this
     * is the part worth writing down:
     *
     *   * a PANEL carries a flag, because its picture is a raster that only
     *     exists at export time. Toggled rather than set, so a flip and a flip
     *     back leaves the figure byte-identical;
     *   * a SHAPE is mirrored in its own path, because its nodes are stored
     *     normalised inside its box -- so `1 - x` and nothing else moves;
     *   * a LINE has its two ENDS reflected rather than its rectangle, because
     *     a stroke keeps its direction in the signs of `w_mm`/`h_mm` and an
     *     arrowhead has to come out on the end it went in on;
     *   * a TEXT box moves and turns, and its words are left alone. Mirrored
     *     glyphs are not what anybody means by flipping a label, and there is
     *     no renderer in this tree that would draw them.
     *
     * A rotation becomes its opposite, whichever axis the mirror is about:
     * reflecting and then turning by t is turning by -t and then reflecting.
     *
     * ONE commit, like every other command here, so a flip is one Ctrl+Z.
     */
    flip(horizontal) {
        const key = horizontal ? "x_mm" : "y_mm";
        const span = horizontal ? "w_mm" : "h_mm";
        const items = this.flipItems();
        if (!items.length) return;

        // Doubled, so reflecting a coordinate is a subtraction and no halving
        // error can creep in between the members of a selection. `Math.min` on
        // the low edges and `Math.max` on the high ones rather than on the
        // stored corner: a line's span is signed, so its box runs backwards.
        const low = (box) => box[key] + Math.min(0, box[span]);
        const high = (box) => box[key] + Math.max(0, box[span]);
        const axis = Math.min(...items.map((item) => low(item.box)))
                   + Math.max(...items.map((item) => high(item.box)));

        const moves = [];
        const operations = [];
        for (const item of items) {
            const box = { ...item.box };
            if (item.stroke) {
                box[key] = axis - box[key];
                box[span] = -box[span];
            } else {
                box[key] = axis - box[key] - box[span];
            }
            if (item.kind === "panel") {
                const flag = horizontal ? "flip_h" : "flip_v";
                // A mirror turns a tilt the other way, as it does for an
                // annotation below: a panel at +30 degrees flips to -30.
                if (box.rotation) box.rotation = (360 - box.rotation) % 360;
                moves.push({ panel_id: item.id,
                             placement: { ...box, [flag]: !box[flag] } });
                continue;
            }
            if (!item.stroke) box.rotation = (360 - (box.rotation || 0)) % 360;
            const changes = { geometry: box };
            if (item.shape) {
                changes.shape = FigureCanvas.flippedShape(item.shape, horizontal);
            }
            operations.push({ op: "update_annotation", annotation_id: item.id,
                              changes: changes });
        }

        if (moves.length) operations.unshift({ op: "move_panels", moves: moves });
        if (!operations.length) return;
        this.state.commit(operations, (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
            for (const operation of operations) {
                if (operation.op !== "update_annotation") continue;
                const target = draft.annotations[operation.annotation_id];
                target.geometry = operation.changes.geometry;
                if (operation.changes.shape) target.shape = operation.changes.shape;
            }
        });
    }

    /** Everything in the selection that can be mirrored, with what each one
     *  needs mirrored beside it. Unlike `arrangeItems` this keeps LINES: their
     *  vector is the one thing about them a flip has an obvious answer for,
     *  where "same width" does not. */
    flipItems() {
        const items = [];
        for (const id of this.selection) {
            const panel = this.state.panel(id);
            if (panel && panel.placement) {
                items.push({ kind: "panel", id: id, box: { ...panel.placement },
                             stroke: false, shape: null });
                continue;
            }
            const annotation = this.state.document.annotations[id];
            if (!annotation) continue;
            items.push({ kind: "annotation", id: id,
                         box: { ...annotation.geometry },
                         stroke: FigureCanvas.isStrokeType(annotation.type),
                         shape: annotation.type === "shape" ? annotation.shape : null });
        }
        return items;
    }

    /**
     * A path mirrored inside its own box.
     *
     * The nodes are stored NORMALISED -- 0 at one edge of the box, 1 at the
     * other -- so the reflection is `1 - x` and the box itself does not move.
     * The curve handles are in the same coordinates as the nodes rather than
     * being offsets from them (see `FigureShapeGeometry.renormalize`, which
     * puts both through one transform), so they reflect the same way. Getting
     * that backwards would leave the corners in the right places with every
     * curve between them bulging the wrong side of the line.
     */
    static flippedShape(shape, horizontal) {
        const axis = horizontal ? "x" : "y";
        const mirror = (point) => (point
            ? { ...point, [axis]: 1 - point[axis] } : null);
        return { ...shape, nodes: (shape.nodes || []).map((node) => ({
            ...node, [axis]: 1 - node[axis],
            in: mirror(node.in), out: mirror(node.out),
        })) };
    }

    // -- split composite -------------------------------------------------

    /**
     * Turn one composite panel into the composite AND a row of single-channel
     * panels.
     *
     * The move this whole plugin is worth building for. Making the same figure
     * by hand is: find the field again, turn off every channel but one,
     * screenshot, repeat, then line five images up and hope they are the same
     * crop. Here the crop is not hoped for -- every derived panel carries the
     * SAME viewport, because it is copied rather than re-found.
     *
     * There used to be a second mode that removed the composite and kept only
     * the channels. It is gone: two buttons side by side read as two settings
     * rather than as one either/or, and deleting the composite is one press of
     * Delete away from the row that is still selected when this returns.
     *
     * Everything arrives in ONE commit: N panels, their layout, and the link
     * between them. That is what makes a five-channel split one Ctrl+Z rather
     * than five, and it is why the operation vocabulary has batch forms at all.
     */
    splitComposite(panelId) {
        const panel = this.state.panel(panelId);
        if (!panel || !panel.placement) return null;
        const channels = (panel.scene.channels || []).filter((c) => c.visible !== false);
        if (channels.length < 2) return null;

        const gutter = this.state.document.settings.style.gutter_mm;
        const place = panel.placement;
        const page = this.page;

        const derived = channels.map((channel) => ({
            panel_id: FigureSchema.newPanelId(),
            source_id: panel.source_id,
            scene: {
                ...JSON.parse(JSON.stringify(panel.scene)),
                // One channel each. The windows, the colours and the region stay
                // the composite's -- a split that re-auto-levelled each channel
                // would produce a row nobody could compare.
                channels: [JSON.parse(JSON.stringify(channel))],
                captured_at: new Date().toISOString(),
            },
            placement: null,
            label: { text: "", auto: true, visible: panel.label.visible },
            // The composite's furniture SETTINGS carry over -- the same corner,
            // the same thickness, the same unit -- but nothing is turned on:
            // five copies of one scale bar across a split row is five times the
            // same measurement, and the row is one field of view.
            //
            // Named from the channel, in the channel's own colour, because that
            // is what the panel now shows and typing five names is the tax this
            // feature exists to remove. A CAPTION and not a title: the title was
            // a fourth way to write a word on a picture and it is gone.
            ...FigureSchema.defaultFurniture({
                scalebar: { ...panel.scalebar, visible: false },
                colorbar: { ...panel.colorbar, visible: false },
                labels: [{
                    label_id: FigureSchema.newLabelId(),
                    text: channel.fullname_at_capture || channel.key,
                    position: "top_left",
                    color: FigureSchema.channelHex(channel.color),
                    size_pt: null, bold: false, italic: false,
                }],
            }),
            render_revision: 1,
            derived_from: { panel_id: panelId, operation: "split_channel",
                            layer: channel.key },
        }));

        const row = [panelId, ...derived.map((entry) => entry.panel_id)];
        const placements = this._rowPlacements(row, place, gutter, page);
        const groupId = FigureSchema.newGroupId();

        const operations = derived.map((entry) => ({ op: "add_panel", panel: entry }));
        operations.push({
            op: "move_panels",
            moves: row.map((id) => ({ panel_id: id, placement: placements[id] })),
        });
        operations.push({
            op: "link_panels",
            group: {
                group_id: groupId, panel_ids: row,
                // The crop and the box, not the channels: a split row shares a
                // field of view and emphatically does not share what is drawn
                // in it, which is the entire point of it.
                sync: ["viewport", "size"],
            },
        });
        // Grouped too, so the row moves as one: the composite and its
        // channels are one figure element. Not when the composite is already
        // in a group (a layout), which would be a group inside a group.
        const grouping = this.groupFor(panelId) ? null
            : { group_id: FigureSchema.newGroupId(), member_ids: row.slice() };
        if (grouping) operations.push({ op: "group_items", group: grouping });

        this.state.commit(operations, (draft) => {
            if (grouping) (draft.groups ||= {})[grouping.group_id] = grouping;
            for (const entry of derived) draft.panels[entry.panel_id] = entry;
            for (const id of row) {
                if (draft.panels[id]) draft.panels[id].placement = placements[id];
            }
            draft.link_groups[groupId] = {
                group_id: groupId, panel_ids: row.slice(), sync: ["viewport", "size"],
            };
            for (const id of row) {
                if (draft.panels[id]) draft.panels[id].link_group = groupId;
            }
        });
        // The channels, reached inside the new group, so Delete still takes
        // just them and leaves the composite.
        this.select(derived.map((entry) => entry.panel_id), false, true);
        return groupId;
    }
    /**
     * Lay a set of panels out in a row from where the original sat, wrapping
     * onto further rows when the page runs out.
     *
     * Wrapping rather than shrinking: a row of nine channels squeezed to an A4
     * width is nine panels too small to read, and the user can always drag them
     * afterwards. The result is ordinary geometry, not a layout mode that has
     * to be maintained.
     */
    _rowPlacements(ids, origin, gutter, page) {
        const available = page ? page.size_mm.w - origin.x_mm : Infinity;
        const perRow = Math.max(1, Math.floor((available + gutter) / (origin.w_mm + gutter)));
        const out = {};
        ids.forEach((id, index) => {
            out[id] = {
                ...origin,
                x_mm: origin.x_mm + (index % perRow) * (origin.w_mm + gutter),
                y_mm: origin.y_mm + Math.floor(index / perRow) * (origin.h_mm + gutter),
                z: origin.z + index,
            };
        });
        return out;
    }

    /**
     * The extra moves a resize owes to everyone linked to this panel.
     *
     * Only on a RESIZE, never on a move. Sharing a size is what keeps a split
     * row comparable; sharing a POSITION would mean the row could never be a
     * row, because dragging one panel would drag them all onto each other.
     */
    _linkedSizeMoves(panel, box) {
        const groupId = panel.link_group;
        const group = groupId && this.state.document.link_groups[groupId];
        if (!group || !group.sync.includes("size")) return [];
        return group.panel_ids
            .filter((id) => id !== panel.panel_id)
            .map((id) => this.state.panel(id))
            .filter((other) => other && other.placement)
            .map((other) => ({
                panel_id: other.panel_id,
                placement: { ...other.placement, w_mm: box.w_mm, h_mm: box.h_mm },
            }));
    }



    // -- the tray --------------------------------------------------------

    /**
     * Panels dragged in from the tray -- one, or a whole multiple selection.
     *
     * Sized from the region each one shows rather than to a fixed box, so a
     * wide field arrives wide: landing every panel as a square and making the
     * user fix the aspect ratio afterwards is squashed tissue waiting to be
     * exported.
     *
     * Several at once are laid out from the drop point rather than dropped on
     * top of each other. A pile at one coordinate looks like ONE panel, and the
     * others are found only by dragging the top one off -- which is a way to
     * lose work that looks exactly like a bug.
     */
    dropFromTray(event) {
        const panelIds = this.readTrayPayload(event.dataTransfer);
        if (!panelIds.length) return;
        event.preventDefault();
        this.placeTrayPanelsAt(panelIds, event);
    }

    /** Tray panels placed where a drop landed: an HTML5 drop's event, or the
     *  desktop app's pointer drag (anything with clientX/clientY). */
    placeTrayPanelsAt(panelIds, event) {
        if (!panelIds || !panelIds.length) return;
        const page = this.page;
        if (!page) return;

        const point = this.surfacePoint(event);
        const sizes = this.traySizes(panelIds, page);
        // The first panel lands centred under the pointer, which is where the
        // user aimed; the rest flow from there.
        const origin = {
            x_mm: Math.max(page.margins_mm.left, point.x - (sizes[0]?.w_mm || 0) / 2),
            y_mm: Math.max(page.margins_mm.top, point.y - (sizes[0]?.h_mm || 0) / 2),
        };
        this.placePanels(panelIds, sizes, origin);
    }

    /** The dragged panel ids. A JSON array is what the tray writes now; the
     *  bare id is still read, because a drag started before a reload would
     *  otherwise arrive as an unexplained no-op. */
    readTrayPayload(transfer) {
        const raw = transfer?.getData("text/x-plexora-panel");
        if (!raw) return [];
        try {
            const parsed = JSON.parse(raw);
            return Array.isArray(parsed) ? parsed.filter(Boolean) : [];
        } catch (error) {
            return [raw];
        }
    }

    /** The size each tray panel wants, from the shape of the region it shows. */
    traySizes(panelIds, page) {
        const width = Math.min(60, page.size_mm.w / 3);
        return panelIds.map((panelId) => {
            const panel = this.state.panel(panelId);
            const viewport = panel?.scene?.viewport;
            const frame = viewport && FigureSchema.frameSize(viewport);
            const aspect = (frame && frame.w) ? frame.h / frame.w : 1;
            return { w_mm: width, h_mm: width * (aspect || 1) };
        });
    }

    /**
     * Put a batch of tray panels onto the page, in ONE commit.
     *
     * One commit because placing four panels is one thing the user did: four
     * would be four undo steps and four saves for a single drag.
     *
     * **Nothing is selected afterwards, on purpose.** This used to end with
     * `select(...)`, which looks helpful and was not: a selection reaches
     * FigureWorkspace.selectionChanged, which asks `contextSidebar()` which
     * contextual panel wants the strip, and a placed panel is an image -- so
     * the image settings took the strip and the PANEL TRAY was hidden. That is
     * mid-assembly: the user has just dragged one of eight panels out of the
     * tray and the tray is where the other seven are. They then had to find
     * the rail item and reopen it for every single panel.
     *
     * A drop is a placement, not a request to inspect. Clicking a panel that is
     * already on the page is what asks for its settings, and that still works
     * exactly as it did -- the difference is that it is now a thing the user
     * says rather than something a drag says on their behalf.
     */
    placePanels(panelIds, sizes, origin) {
        const page = this.page;
        if (!page || !panelIds.length) return;
        const boxes = FigureCanvas.freePlacements(
            sizes, page, this.occupiedBoxes(),
            this.state.document.settings.style.gutter_mm, origin);

        let z = this.nextZ();
        const moves = panelIds.map((panelId, index) => ({
            panel_id: panelId,
            placement: { page_id: this.pageId, ...boxes[index], z: z++ },
        })).filter((move) => this.state.panel(move.panel_id));
        if (!moves.length) return;

        this.state.commit([{ op: "move_panels", moves: moves }], (draft) => {
            for (const move of moves) draft.panels[move.panel_id].placement = move.placement;
        });
        // `select` used to do both of these as a side effect. Done here
        // explicitly instead: the page has to be redrawn because the panels are
        // on it now, and the tray has to be told because the panels have left
        // it -- and the tray's own selection was previously cleared only
        // because a canvas selection cleared it.
        this.render();
        this.onPlaced(moves.map((move) => move.panel_id));
    }

    /** Everything already standing on this page, as plain boxes. */
    occupiedBoxes() {
        return FigureSchema.panelsOnPage(this.state.document, this.pageId)
            .map((panel) => ({ ...panel.placement }));
    }

    static overlaps(a, b) {
        return a.x_mm < b.x_mm + b.w_mm && a.x_mm + a.w_mm > b.x_mm
            && a.y_mm < b.y_mm + b.h_mm && a.y_mm + a.h_mm > b.y_mm;
    }

    /**
     * Where a batch of new boxes should go on a page that already has things
     * on it.
     *
     * A suggestion, not a template: the result is ordinary geometry the user
     * drags immediately afterwards. What it guarantees is only the thing that
     * cannot be recovered from by dragging -- that nothing lands exactly on top
     * of something else, which hides it.
     *
     * Left to right from the origin, wrapping down a row when the right margin
     * is reached and stepping past anything already in the way. When the page
     * genuinely has no room left the remainder cascades from the origin, offset
     * by a gutter each: still visible, still obviously new, and honest about
     * the page being full.
     *
     * Pure and static so the arithmetic can be checked without a browser.
     */
    static freePlacements(sizes, page, occupied, gutter, origin) {
        const left = origin ? origin.x_mm : page.margins_mm.left;
        const top = origin ? origin.y_mm : page.margins_mm.top;
        const right = page.size_mm.w - page.margins_mm.right;
        const floor = page.size_mm.h - page.margins_mm.bottom;
        const taken = (occupied || []).map((box) => ({ ...box }));

        const out = [];
        let x = left;
        let y = top;
        let rowHeight = 0;

        for (const size of sizes) {
            let box = null;
            // Bounded rather than "until it fits": a page crowded with narrow
            // panels can otherwise step forward a fraction of a millimetre at a
            // time, and a layout helper must not be able to hang the tab.
            for (let attempt = 0; attempt < 400 && !box; attempt += 1) {
                if (x + size.w_mm > right + 0.001 && x > left) {
                    x = left;
                    y += (rowHeight || size.h_mm) + gutter;
                    rowHeight = 0;
                }
                if (y + size.h_mm > floor + 0.001 && y > top) break;
                const candidate = { x_mm: x, y_mm: y, w_mm: size.w_mm, h_mm: size.h_mm };
                const clash = taken.find((other) => FigureCanvas.overlaps(candidate, other));
                if (!clash) box = candidate;
                else x = clash.x_mm + clash.w_mm + gutter;
            }
            if (!box) {
                const step = gutter * (out.length + 1);
                box = { x_mm: left + step, y_mm: top + step, w_mm: size.w_mm, h_mm: size.h_mm };
            }
            out.push(box);
            taken.push(box);
            rowHeight = Math.max(rowHeight, box.h_mm);
            x = box.x_mm + box.w_mm + gutter;
            y = box.y_mm;
        }
        return out;
    }

    nextZ() {
        return FigureSchema.nextZ(this.state.document, this.pageId, "panel");
    }

}
