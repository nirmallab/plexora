/**
 * drawToolbar.js - the drawing tools, on the image.
 *
 * A glass bar at the top centre of the image with the ways to draw a region:
 * a hand (the ROI panel's Select, QC's Pan), Polygon, Freehand, Rectangle and
 * magic select. The ROI panel shows it while its tools are armed; the QC
 * panel while a category picked from Add ROIs is in hand, with that category
 * before the tools (a click changes it). Core, so the panels (and the SCIMAP
 * notebook's ROI map) draw with one bar, and each owner makes its own.
 *
 * DONE, after the tools, for an owner that passes `onDone`: a word, not a ×,
 * whose tick pulses while its save goes and that then says "Saved" (`doneState`),
 * so finishing is something the person can see to do. What it does is the
 * owner's (the ROI panel and the notebook go back to Select, QC puts the bar
 * away); the bar offers that, and `confirm(text)`, a short note under it for
 * what the button cannot say -- "Not saved yet", "ROIs kept" -- that goes by
 * itself.
 *
 * Magic select's own choices are not a second bar. They open out of this
 * one, to the right of the wand, while magic select is the tool, in two
 * groups: the mode -- what a mark does: Add, Extend, Subtract -- and the
 * tool -- how it is made: Click, Box, Lasso, Polygon, Paint. Any tool works in
 * any mode. The tools open beside the wand; the modes are a strip of short
 * words under the bar (or in the owner's `modeHost`), headed by the category
 * the mark goes into (`setHead`); the ROI Extend and Subtract change is
 * named in their tooltip. The mode ids stay new/add/remove (segmentService
 * plans by them); only the words say Add, Extend, Subtract. A second
 * click on the wand folds them back in. The owner's magic select drives them
 * through `magicBars()`: show({owner, mode, tool, onMode, onTool, modeHost})
 * returns a handle {setMode, setTool, setTarget, setHead, setBusy, hide, isShown} for
 * that owner alone.
 *
 * The name of the button under the pointer shows under the bar at once
 * (`named`): the browser's own tooltip came a second or two late.
 *
 * ANCHORED BY ITS CLOSED WIDTH. The bar is centred on everything but the
 * options, so opening them grows it to the right and the wand stays under the
 * pointer that clicked it: the click that folds them away lands where the
 * first one did. Only a canvas too narrow for the open bar moves it left, and
 * only as far as it must.
 *
 * Not docked through canvasLayout: a top-centre dock keeps what it holds
 * centred as it grows, which is what the anchor above exists to avoid. The
 * bar sits under whatever that dock holds (the Back pill) instead, by the
 * height the layout publishes, so the two never share pixels (viewer.css).
 *
 * Built on first use rather than in the constructor: the panels' controllers
 * are made for every project opened, whether the bar is ever shown or not.
 */
class PlexoraDrawBar {

    /**
     * @param {object} options
     * @param {string} options.id          the bar's element id; its buttons are `${buttonId}_${tool}`
     * @param {string} options.buttonId
     * @param {string} options.label       what the toolbar is, to a screen reader
     * @param {Array}  options.tools       [{id, icon, label}]; a tool `magic` opens the options
     * @param {Function} options.onTool    (toolId) => void
     * @param {Function} [options.onCategory]  (anchor) => void: a category before the tools
     * @param {Function} [options.onDone]      () => void: Done after them (`onClose`, its older name, still works)
     * @param {Element|Function} [options.host] where the bar sits (or a function giving it): the image viewer's
     *                                          canvas when not given. The SCIMAP notebook's ROI map passes its own.
     * @param {Function} [options.glyph]       (icon) => Element: a button's icon, for a page without
     *                                          FontAwesome; each tool's and mode's `icon` is passed to it
     */
    constructor({ id = "plx_draw_bar", buttonId = "plx_draw_tool", label = "Drawing tools",
                  tools = PlexoraDrawBar.TOOLS, onTool = null, onCategory = null,
                  onDone = null, onClose = null, host = null, glyph = null } = {}) {
        this.id = id;
        this.buttonId = buttonId;
        this.label = label;
        this.toolList = tools;
        this.onTool = onTool;
        this.onCategory = onCategory;
        this.onDone = onDone || onClose;
        this._noteTimer = null;
        this.hostGiven = host;
        this.glyph = glyph;
        this.root = null;
        this.buttons = {};       // tool id -> button
        this.modeButtons = {};   // magic select mode id -> button
        //: While magic select's options are out: who opened them, and what
        //: their clicks report to.
        this.magic = null;
        this.open = false;
        this.mode = "new";
        this.magicTool = "click";
        this.magicToolButtons = {};   // magic select tool id -> button
        this.busy = false;
        this.categoryShown = { words: "", color: "" };
        this._sizes = null;
    }

    /** The shapes and magic select; each owner puts its own hand first. */
    static get TOOLS() {
        return [
            { id: "polygon", icon: "fas fa-draw-polygon", label: "Polygon" },
            { id: "freehand", icon: "fas fa-pen-nib", label: "Freehand" },
            { id: "rectangle", icon: "far fa-square", label: "Rectangle" },
            { id: "magic", icon: "fas fa-wand-magic-sparkles", label: "Magic select" },
        ];
    }

    /** Magic select's modes: what a mark does. */
    static get MODES() {
        return [
            { id: "new", icon: "far fa-square-plus", label: "Add" },
            { id: "add", icon: "fas fa-circle-plus", label: "Extend" },
            { id: "remove", icon: "fas fa-circle-minus", label: "Subtract" },
        ];
    }

    /** Magic select's tools: how a mark is made. */
    static get MAGIC_TOOLS() {
        return [
            { id: "click", icon: "fas fa-arrow-pointer", label: "Click" },
            { id: "box", icon: "fas fa-expand", label: "Box" },
            { id: "lasso", icon: "fas fa-draw-polygon", label: "Lasso round it" },
            { id: "polygon", icon: "fas fa-bezier-curve", label: "Polygon round it" },
            { id: "paint", icon: "fas fa-paintbrush", label: "Paint over it" },
        ];
    }

    //: How long Done's note stays under the bar, in ms: read at a glance, then out of the way.
    static get NOTE_MS() { return 2200; }

    //: Clearance from the canvas's edges, in px (canvasLayout's EDGE).
    static get EDGE() { return 12; }

    static host() {
        return document.getElementById("openseadragon_wrapper")
            || document.querySelector(".openseadragon-container")?.parentElement || null;
    }

    /** No `title`: the name shows under the bar instead (`named`). `make`: the owner's icon maker, else a
     *  FontAwesome class. */
    static button(className, { icon, label }, make = null) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = className;
        button.setAttribute("aria-label", label);
        let glyph = make ? make(icon) : null;
        if (!glyph) {
            glyph = document.createElement("span");
            glyph.className = icon;
        }
        glyph.setAttribute("aria-hidden", "true");
        button.appendChild(glyph);
        return button;
    }

    /** Where the bar sits: the owner's host, else the image viewer's canvas. */
    hostElement() {
        const given = typeof this.hostGiven === "function" ? this.hostGiven() : this.hostGiven;
        return given || PlexoraDrawBar.host();
    }

    build() {
        const root = document.createElement("div");
        root.className = "plx-draw-bar";
        root.id = this.id;
        root.setAttribute("role", "toolbar");
        root.setAttribute("aria-label", this.label);

        // What is being marked, before the tools: its colour and name.
        if (this.onCategory) {
            const category = document.createElement("button");
            category.type = "button";
            category.className = "plx-draw-bar-category";
            category.setAttribute("aria-haspopup", "true");
            category.setAttribute("aria-expanded", "false");
            const dot = document.createElement("span");
            dot.className = "plx-draw-bar-dot";
            dot.setAttribute("aria-hidden", "true");
            const words = document.createElement("span");
            words.className = "plx-draw-bar-words";
            category.append(dot, words);
            category.addEventListener("click", () => this.onCategory?.(category));
            this.named(category, "Change what you are marking");
            root.appendChild(category);
            this.category = category;
            this.categoryWords = words;
        }

        const tools = document.createElement("div");
        tools.className = "plx-draw-bar-group plx-draw-bar-tools";
        for (const tool of this.toolList) {
            const button = PlexoraDrawBar.button("plx-draw-bar-button", tool, this.glyph);
            button.id = `${this.buttonId}_${tool.id}`;
            button.dataset.tool = tool.id;
            button.setAttribute("aria-pressed", "false");
            button.addEventListener("click", () => this.onTool?.(tool.id));
            this.named(button, tool.label);
            tools.appendChild(button);
            this.buttons[tool.id] = button;
        }
        this.buttons.magic?.setAttribute("aria-controls", `${this.id}_magic`);
        root.appendChild(tools);

        // Magic select's options: a grid track that opens from nothing to
        // their width, so they slide out of the wand rather than appear.
        const drawer = document.createElement("div");
        drawer.className = "plx-draw-bar-drawer";
        drawer.id = `${this.id}_magic`;
        const inner = document.createElement("div");
        inner.className = "plx-draw-bar-drawer-inner";
        const rule = document.createElement("span");
        rule.className = "plx-draw-bar-rule";
        rule.setAttribute("aria-hidden", "true");
        inner.appendChild(rule);
        const marks = document.createElement("div");
        marks.className = "plx-draw-bar-group plx-draw-bar-modes plx-draw-bar-marks";
        marks.setAttribute("role", "radiogroup");
        marks.setAttribute("aria-label", "How a mark is made");
        for (const tool of PlexoraDrawBar.MAGIC_TOOLS) {
            const button = PlexoraDrawBar.button("plx-draw-bar-button plx-draw-bar-mode", tool, this.glyph);
            button.dataset.magicTool = tool.id;
            button.setAttribute("role", "radio");
            button.setAttribute("aria-checked", "false");
            button.addEventListener("click", () => this.magic?.onTool?.(tool.id));
            this.named(button, tool.label);
            marks.appendChild(button);
            this.magicToolButtons[tool.id] = button;
        }
        inner.appendChild(marks);
        this.modeStrip = this.buildModeStrip();
        drawer.appendChild(inner);
        root.appendChild(drawer);

        // Done: its word on the button, so it needs no name under the bar.
        if (this.onDone) {
            const done = document.createElement("button");
            done.type = "button";
            done.className = "plx-draw-bar-done";
            const glyph = (this.glyph && this.glyph("fas fa-check"))
                || Object.assign(document.createElement("span"), { className: "fas fa-check" });
            glyph.setAttribute("aria-hidden", "true");
            // Done and Saved stacked in one cell, so one takes the other's
            // place without the bar changing width (doneState). Only those
            // two: a wider word reserved here leaves Done with a gap beside it.
            const words = document.createElement("span");
            words.className = "plx-draw-bar-done-words";
            this.doneWords = {};
            for (const [state, text] of [["done", "Done"], ["saved", "Saved"]]) {
                const word = document.createElement("span");
                word.dataset.state = state;
                word.textContent = text;
                words.appendChild(word);
                this.doneWords[state] = word;
            }
            done.append(glyph, words);
            done.addEventListener("click", () => this.onDone?.());
            root.appendChild(done);
            this.doneButton = done;
            this.doneState(null);
        }

        // Done's note, under the bar. A live region from the start, empty until
        // it has something to say: one that appears and fills in the same tick
        // is the shape screen readers miss (services/toast.js).
        const note = document.createElement("span");
        note.className = "plx-draw-bar-note";
        note.setAttribute("role", "status");
        note.setAttribute("aria-live", "polite");
        root.appendChild(note);
        this.note = note;

        // The name of the button under the pointer, centred under the bar.
        // Its button's aria-label already says it to a screen reader.
        const name = document.createElement("span");
        name.className = "plx-draw-bar-name";
        name.setAttribute("aria-hidden", "true");
        root.appendChild(name);
        this.name = name;

        // A press on the bar is never a press on the image under it.
        for (const event of ["pointerdown", "mousedown", "click", "dblclick", "wheel"]) {
            root.addEventListener(event, (e) => e.stopPropagation());
        }

        this.root = root;
        this.tools = tools;
        this.drawer = drawer;
        this.drawerInner = inner;
        this.applyMagic();
        this.setMode(this.mode);
        this.setMagicTool(this.magicTool);
        this.setBusy(this.busy);
        this.setCategory(this.categoryShown);
    }

    // -- on screen -------------------------------------------------------

    /** Over the image. */
    show() {
        const host = this.hostElement();
        if (!host) return;
        if (!this.root) this.build();
        if (this.root.parentNode !== host) host.appendChild(this.root);
        this.root.hidden = false;
        this.anchor();
        this.placeModeStrip();
        // The canvas narrows and widens under it (the window, the sidebar, a
        // section pane): the open bar must still fit.
        if (!this._sizes && typeof ResizeObserver === "function") {
            this._sizes = new ResizeObserver(() => this.anchor());
            this._sizes.observe(host);
        }
    }

    hide() {
        this._sizes?.disconnect();
        this._sizes = null;
        if (!this.root) return;
        this.showName(null);
        this.clearNote();
        this.doneState(null);
        if (this.modeStrip) this.modeStrip.hidden = true;
        this.root.hidden = true;
        this.root.remove();
    }

    get shown() {
        return Boolean(this.root && !this.root.hidden && this.root.parentNode);
    }

    destroy() {
        this.modeStrip?.remove();
        this.hide();
        this.magic = null;
        this.root = null;
    }

    /**
     * Centre the bar on everything but magic select's options, and keep it
     * inside the canvas when they are out.
     *
     * `left` (viewer.css) is the middle of the canvas, clear of any band down
     * either side; this sets how far left of that the bar starts. Measured
     * rather than written into the stylesheet as a sum of button widths, so a
     * tool added later is centred too. The options' track is subtracted as it
     * stands, which is its whole width when closing and none when opening.
     */
    anchor() {
        const root = this.root;
        const host = root?.parentNode;
        if (!host || root.hidden || typeof getComputedStyle !== "function") return;
        const box = root.getBoundingClientRect();
        if (!box.width) return;
        const closed = box.width - this.drawer.getBoundingClientRect().width;
        let shift = -closed / 2;
        if (this.open) {
            const room = getComputedStyle(host);
            const insetLeft = parseFloat(room.getPropertyValue("--plx-inset-left")) || 0;
            const insetRight = parseFloat(room.getPropertyValue("--plx-inset-right")) || 0;
            const width = host.clientWidth;
            const middle = insetLeft + (width - insetLeft - insetRight) / 2;
            const full = closed + this.drawerInner.scrollWidth;
            const furthest = width - insetRight - PlexoraDrawBar.EDGE - middle - full;
            shift = Math.max(insetLeft + PlexoraDrawBar.EDGE - middle, Math.min(shift, furthest));
        }
        root.style.setProperty("--plx-draw-bar-shift", `${Math.round(shift)}px`);
    }

    // -- the name under the bar ------------------------------------------

    /** Show `label` under the bar the moment the pointer (or the keyboard's
     *  focus) is on `button`, and take it away when it leaves. */
    named(button, label) {
        const show = () => this.showName(label);
        const hide = () => this.showName(null);
        button.addEventListener("pointerenter", show);
        button.addEventListener("pointerleave", hide);
        button.addEventListener("focus", show);
        button.addEventListener("blur", hide);
    }

    /** Kept as the last name while it fades, so the text does not blank first. */
    showName(label) {
        if (!this.name) return;
        if (label) this.clearNote();   // the pointer has moved on: the next tool's name, not the last note
        if (label) this.name.textContent = label;
        this.name.classList.toggle("is-shown", Boolean(label));
    }

    // -- Done's note -----------------------------------------------------

    /**
     * A short note under the bar: what Done left behind -- "ROIs saved". With
     * a tick, and gone after NOTE_MS. `busy` ("Saving…") has no tick and stays
     * until the next note replaces it; `warn` (a save that did not land) has
     * no tick, is amber, and stays twice as long.
     */
    confirm(text, { busy = false, warn = false } = {}) {
        if (!this.root) this.build();
        clearTimeout(this._noteTimer);
        this._noteTimer = null;
        this.showName(null);
        const note = this.note;
        for (const child of [...note.children]) child.remove();
        if (!busy && !warn) {
            const tick = (this.glyph && this.glyph("fas fa-check"))
                || Object.assign(document.createElement("span"), { className: "fas fa-check" });
            tick.setAttribute("aria-hidden", "true");
            note.appendChild(tick);
        }
        const words = document.createElement("span");
        words.textContent = text;
        note.appendChild(words);
        note.classList.toggle("is-busy", Boolean(busy));
        note.classList.toggle("is-warn", Boolean(warn));
        note.classList.add("is-shown");
        if (!busy) this._noteTimer = setTimeout(() => this.clearNote(), PlexoraDrawBar.NOTE_MS * (warn ? 2 : 1));
    }

    /**
     * Done says how its save went, on the button itself (owner, 2026-12-20):
     * its tick pulses while the save is on its way, then it says "Saved" for
     * NOTE_MS, then Done again. null puts Done back at once.
     */
    doneState(state) {
        const button = this.doneButton;
        if (!button) return;
        clearTimeout(this._doneTimer);
        this._doneTimer = null;
        const shown = state === "saving" || state === "saved" ? state : "done";
        button.dataset.state = shown;
        button.setAttribute("aria-busy", shown === "saving" ? "true" : "false");
        for (const [id, word] of Object.entries(this.doneWords || {})) {
            word.classList.toggle("is-shown", id === (shown === "saved" ? "saved" : "done"));
        }
        if (shown === "saved") {
            this._doneTimer = setTimeout(() => this.doneState(null), PlexoraDrawBar.NOTE_MS);
        }
    }

    clearNote() {
        clearTimeout(this._noteTimer);
        this._noteTimer = null;
        this.note?.classList.remove("is-shown");
    }

    get noting() {
        return Boolean(this.note && this.note.classList.contains("is-shown"));
    }

    // -- state -----------------------------------------------------------

    /**
     * Which tool is in hand (lit), and which can be picked (`disabled(id)`).
     * The tool in hand is never disabled: a wand that cannot be clicked is a
     * wand whose options cannot be folded away.
     */
    render(tool, disabled = () => false) {
        if (!this.root) return;
        for (const [id, button] of Object.entries(this.buttons)) {
            const active = id === tool;
            button.classList.toggle("is-active", active);
            button.setAttribute("aria-pressed", active ? "true" : "false");
            button.disabled = !active && Boolean(disabled(id));
        }
    }

    /** What is being marked: its name and colour, on the category button. */
    setCategory({ words = "", color = "" } = {}) {
        this.categoryShown = { words, color };
        if (!this.category) return;
        this.categoryWords.textContent = words;
        this.category.style.setProperty("--plx-draw-bar-color", color || "var(--text-muted)");
        this.category.setAttribute("aria-label", words ? `Marking ${words}: change it` : "Pick what to mark");
        this.anchor();
    }

    applyMagic() {
        if (!this.root) return;
        const open = this.open;
        this.root.classList.toggle("is-magic", open);
        this.buttons.magic?.setAttribute("aria-expanded", open ? "true" : "false");
        // Folded away, its buttons are out of the tab order and the tree.
        this.drawer.inert = !open;
        this.drawer.setAttribute("aria-hidden", open ? "false" : "true");
        this.placeModeStrip();
        this.anchor();
    }

    setOpen(open) {
        if (this.open === open && this.root) return;
        this.open = open;
        this.applyMagic();
    }

    setMode(mode) {
        this.mode = mode;
        if (!this.root) return;
        for (const [id, button] of Object.entries(this.modeButtons)) {
            button.setAttribute("aria-checked", id === mode ? "true" : "false");
        }
        this.root.dataset.mode = mode;
    }

    /** The modes as words, after the category they mark: [Tumor] Add, Extend, Subtract. */
    buildModeStrip() {
        const strip = document.createElement("div");
        strip.className = "plx-magic-modes";
        strip.setAttribute("role", "radiogroup");
        strip.setAttribute("aria-label", "What magic select does");
        strip.hidden = true;
        this.modeButtons = {};
        // The category, first: what Add makes an ROI of, and what Extend and
        // Subtract change. Not a button: it is picked where categories are.
        const head = document.createElement("span");
        head.className = "plx-magic-head";
        head.hidden = true;
        const dot = document.createElement("span");
        dot.className = "plx-magic-head-dot";
        dot.setAttribute("aria-hidden", "true");
        const name = document.createElement("span");
        name.className = "plx-magic-head-text";
        head.append(dot, name);
        strip.appendChild(head);
        this.modeHead = head;
        this.modeHeadText = name;
        for (const mode of PlexoraDrawBar.MODES) {
            const button = document.createElement("button");
            button.type = "button";
            button.className = "plx-magic-mode is-" + mode.id;
            button.dataset.mode = mode.id;
            button.setAttribute("role", "radio");
            button.setAttribute("aria-checked", "false");
            const glyph = (this.glyph && this.glyph(mode.icon)) || Object.assign(document.createElement("span"), { className: mode.icon });
            glyph.setAttribute("aria-hidden", "true");
            const text = document.createElement("span");
            text.className = "plx-magic-mode-text";
            button.append(glyph, text);
            this.modeText = this.modeText || {};
            this.modeText[mode.id] = text;
            button.addEventListener("click", () => {
                if (button.getAttribute("aria-disabled") === "true") return;
                this.magic?.onMode?.(mode.id);
            });
            strip.appendChild(button);
            this.modeButtons[mode.id] = button;
        }
        for (const event of ["pointerdown", "mousedown", "click", "dblclick", "wheel"]) {
            strip.addEventListener(event, (e) => e.stopPropagation());
        }
        this.setTarget(null);
        return strip;
    }

    /** The category at the head of the strip, {words, color}; no words hides it. */
    setHead({ words = "", color = "" } = {}) {
        if (!this.modeHead) return;
        this.modeHead.hidden = !words;
        this.modeHeadText.textContent = words;
        this.modeHead.title = words ? "Marking " + words : "";
        this.modeHead.style.setProperty("--plx-magic-head-color", color || "var(--text-muted)");
    }

    /** The ROI Extend and Subtract change (its name), or null: then they wait for one. The words stay short
     *  (owner, 2026-12-20); the name is in the tooltip. */
    setTarget(name) {
        this.target = name || null;
        if (!this.modeButtons) return;
        const words = { new: "Add", add: "Extend", remove: "Subtract" };
        const verbs = { add: "extend", remove: "subtract from" };
        for (const [id, button] of Object.entries(this.modeButtons)) {
            this.modeText[id].textContent = words[id];
            const waiting = id !== "new" && !this.target;
            button.setAttribute("aria-disabled", waiting ? "true" : "false");
            button.title = id === "new" ? "Add a new ROI"
                : waiting ? "Pick an ROI, or add one, to " + verbs[id]
                : (id === "add" ? "Extend " : "Subtract from ") + this.target;
        }
    }

    /** The strip where it goes: the owner's host, else under the bar. */
    placeModeStrip() {
        const strip = this.modeStrip;
        if (!strip) return;
        const host = this.magic?.modeHost || this.root;
        if (host && strip.parentNode !== host) host.appendChild(strip);
        strip.classList.toggle("is-under-bar", host === this.root);
        strip.hidden = !this.open;
        this.root?.classList.toggle("has-mode-strip", this.open && host === this.root);
    }

    setMagicTool(tool) {
        this.magicTool = tool;
        if (!this.root) return;
        for (const [id, button] of Object.entries(this.magicToolButtons)) {
            button.setAttribute("aria-checked", id === tool ? "true" : "false");
        }
        this.root.dataset.magicTool = tool;
    }

    /** The wand breathes while an outline is on its way. */
    setBusy(busy) {
        this.busy = Boolean(busy);
        this.buttons.magic?.setAttribute("aria-busy", this.busy ? "true" : "false");
    }

    /** Magic select's options, for the owner's magic select to drive. */
    magicBars() {
        return {
            show: ({ owner, mode = "new", tool = "click", onMode = null, onTool = null,
                     modeHost = null } = {}) => {
                if (!this.root) this.build();
                this.magic = { owner, onMode, onTool, modeHost };
                this.setHead({});
                this.setMode(mode);
                this.setMagicTool(tool);
                this.setOpen(true);
                const mine = () => Boolean(this.magic && this.magic.owner === owner);
                return {
                    setMode: (next) => { if (mine()) this.setMode(next); },
                    setTool: (next) => { if (mine()) this.setMagicTool(next); },
                    setTarget: (name) => { if (mine()) this.setTarget(name); },
                    setHead: (head) => { if (mine()) this.setHead(head); },
                    setBusy: (busy) => { if (mine()) this.setBusy(busy); },
                    hide: () => {
                        if (!mine()) return;
                        this.magic = null;
                        this.setOpen(false);
                    },
                    isShown: () => mine() && this.open,
                };
            },
            hide: () => {
                this.magic = null;
                this.setOpen(false);
            },
        };
    }
}

window.PlexoraDrawBar = PlexoraDrawBar;
