/**
 * toolLoader.js - Always loaded, unlike a plugin's own scripts, which are fetched
 * lazily and named by the plugin's descriptor (see plexora/api/plugin.py's
 * Plugin.scripts and asset_urls).
 * Intercepts the navbar Tools-menu links so opening/closing an addon tool mid-session
 * never navigates: on first open it fetches the tool's sidebar HTML, stylesheets and
 * scripts from `/<datasource>/tools/<tool>/panel`, injects all three, and hands off to
 * main.js's `__plexora.activatePlugin()` to register the plugin exactly as it
 * would be at boot. Later opens just toggle visibility -- nothing is re-fetched.
 *
 * The row is a TOGGLE: picking it for a tool that is already on screen closes
 * that tool rather than re-opening what is already open. Its shortcut is a
 * synthetic click on the same element (keyboardShortcuts.js), so the key
 * toggles for free and cannot come to mean something the row does not.
 *
 * Each tool gets its OWN mount inside the shared slot. That was not so while
 * gating was the only plugin: the fragment was written straight to
 * `slot.innerHTML`, which is a whole-slot replace. With a second plugin that is
 * destructive in a way nothing reports -- opening B wipes A's panel out of the
 * DOM while A's controller keeps the element handles it took at setup(), and the
 * re-open path here (which only unhides the slot) then shows an empty panel and
 * a live controller wired to nodes that are no longer on the page.
 *
 * THREE STATES, kept apart on purpose, because collapsing any two of them is
 * what made a second plugin unusable:
 *
 *   LOADED  - the tool's record, panel DOM, controller and cached data exist. It
 *             has a card in the sidebar and draws nothing.
 *   VISIBLE - it contributes a layer to the image. Several tools may be visible
 *             at once, and the card order is the order they stack in.
 *   ACTIVE  - it is the one the shared Cells control, the opacity slider, picking
 *             and the gate flows act on, and the one whose panel is expanded.
 *             Exactly one, or none.
 *
 * Opening a tool makes it all three and stands the previous one down to LOADED,
 * so the default is still one thing on screen. Turning another card's eye back on
 * is what stacks them -- one click, and it is the whole feature. That click also
 * PINS the layer, and a pinned layer is exempt from the stand-down: the default
 * is for the first switch, not a rule that keeps dismantling a stack somebody
 * built on purpose.
 *
 * The one exception to single-active is a COEXISTING PAIR: two tools opened
 * together through openToolAlongside(), which stay expanded and drawn side by
 * side while the selection moves freely between them. Cell Explorer's Overlay
 * ROI row is the only caller, because its ROI composition card summarises the
 * cells under an overlay that has to still be drawn for the answer to mean
 * anything. Opening a third tool, or closing either half, dissolves the pair --
 * the exception never outlives the pairing that justified it.
 *
 * Visibility of the PANELS is therefore a function of each entry's own
 * `collapsed` flag, applied in `paint()`, rather than something each call site
 * toggles for itself.
 *
 * Switching away also has to TELL the tool. A sidebar panel can be hidden and
 * left running, but a tool that reaches outside its panel -- viewer-canvas
 * pointer handlers, document-level keyboard shortcuts -- has to stand those down
 * or it keeps eating input for a panel the user cannot see. That is what
 * `onHide()` is for (see pluginRegistry.js); `onVisibilityChange()` is its
 * counterpart for the eye toggle, and `ctx.onCleanup` remains the full-teardown
 * path for when a plugin is removed outright.
 *
 * Deliberately kept off the `__plexora` object: that object is created fresh by
 * main.js (`const __plexora = window.__plexora = {...}`), which -- because this
 * script runs first in document order -- would clobber anything stored on it before
 * main.js's own init() runs.
 */
window.PlexoraToolLoader = (function () {
    //: toolName -> { slotIds, sidebarController, visible, collapsed, pinned }
    const loadedTools = new Map();

    //: The tool the shared controls point at, or null when none is. Every
    //: activation decision is derived from this rather than tracked per element.
    let activeToolName = null;

    //: The viewer's OWN path, read before anything can route away from it.
    //: appRouter puts /settings and the rest over the live viewer with
    //: pushState, and a `?tool=` written onto one of those addresses would both
    //: be nonsense and survive the Back that returns here. See rememberTool().
    const homePath = typeof window !== "undefined" && window.location
        ? window.location.pathname : "";

    //: The one sanctioned exception to single-active: a Set of exactly two tool
    //: names that stay expanded and drawn together. Cell Explorer opens ROI this
    //: way, because its ROI composition card only means anything while the
    //: metadata overlay it summarises is still on screen underneath. Kept
    //: deliberately narrow -- only openToolAlongside() forms a pair, and a third
    //: tool or closing either half dissolves it rather than leaving a standing
    //: exception behind.
    let coexistPair = null;

    /** The other half of the engaged pair, or null. */
    function pairPartner(name) {
        if (!coexistPair || !coexistPair.has(name)) return null;
        let partner = null;
        coexistPair.forEach((other) => { if (other !== name) partner = other; });
        return partner;
    }

    /** Whether `name` is sharing the screen with whichever tool is selected. A
     *  pair is only ever engaged AROUND the active tool, so a name still in
     *  coexistPair while the active tool is not in it is stale, not coexisting. */
    function isCoexisting(name) {
        return Boolean(coexistPair && coexistPair.has(name)
            && coexistPair.has(activeToolName));
    }

    /**
     * Whether this tool is ON SCREEN, which is the question the Tools-menu row
     * toggles against.
     *
     * Not the same as `loadedTools.has()`. A tool stood down when another one
     * opened is still loaded -- its data, its colours and its panel are all
     * intact -- and picking its row is a request to bring it back, not to close
     * something the user cannot see. Both halves of a coexisting pair count,
     * because both are on screen and either can be the one being closed.
     */
    function isOpen(name) {
        const entry = loadedTools.get(name);
        if (!entry) return false;
        return (name === activeToolName || isCoexisting(name)) && !entry.collapsed;
    }

    const HIDDEN = "tool-panel-hidden";
    //: A real card built while its placeholder is still up (showPlaceholder).
    const PENDING = "tool-card-pending";
    //: Tools whose placeholder is up.
    const pending = new Set();
    const MOUNT_ATTR = "data-tool-panel";
    const CARD_ATTR = "data-tool-card";
    //: What a plugin stages in its panel for the card's header. See liftExtras.
    const EXTRAS_ATTR = "data-tool-extras";
    const ACCENT_ATTR = "data-tool-accent";

    //: How many card hues viewer.css defines. Slots wrap past this, so two cards
    //: can end up the same colour -- no worse than the single shared accent this
    //: replaced, and it takes nine tools in one session to get there.
    const ACCENT_SLOTS = 8;

    //: toolName -> the slot it drew. Never released, not even when the tool is
    //: removed: a tool closed and reopened comes back the colour it was, so the
    //: user's "the green one" outlives the card.
    const accentByTool = new Map();

    //: The one slot that gets cards. `tool_panel_legacy_slot` is off-screen
    //: scaffolding (gating mounts its download panel there); wrapping that in a
    //: card would put a draggable header on something nobody can see.
    const CARD_SLOT = "tool_panel_slot";

    //: The drag-to-restack binding, created once the first card exists.
    let sortable = null;

    function detach(node) {
        if (!node) return;
        if (node.remove) node.remove();
        else node.parentNode?.removeChild?.(node);
    }

    /** The Tools-menu row that opens this tool, which is where both the card's
     *  name and its printed key come from. */
    function toolLink(toolName) {
        return document.querySelector?.(`a[data-tool="${toolName}"]`) || null;
    }

    /**
     * The tool's human name, taken from the Tools-menu link that opens it, so a
     * plugin does not have to send its label twice.
     *
     * The LABEL SPAN, not the whole row. keyboardShortcuts.js prints the chord
     * into a `.nav-item-key` inside that same row, and taking the row's
     * `textContent` swept it up -- which is how the card came to be titled
     * "Cell Explorer⌘E". The fallback, for a row with no label span, subtracts
     * the key for the same reason.
     */
    function toolLabel(toolName) {
        const link = toolLink(toolName);
        const named = link?.querySelector?.(".nav-item-label")?.textContent?.trim?.();
        if (named) return named;
        const whole = link?.textContent?.trim?.() || "";
        const key = toolShortcut(toolName);
        const text = key && whole.endsWith(key)
            ? whole.slice(0, -key.length).trim()
            : whole;
        return text || toolName;
    }

    /**
     * The printed shortcut for this tool ("⌘E", "Ctrl+E"), or "" for a tool
     * that declared none.
     *
     * Read off the menu row rather than formatted again here: what a chord
     * looks like on this platform is keyboardShortcuts.js's single answer, and
     * a chord that LOST a clash prints nothing at all -- a card that formatted
     * the attribute itself would advertise a key that does nothing.
     *
     * Registering first because that is what prints it. The scan is deferred
     * and this can run before it: a server-rendered ?tool=... page builds its
     * card from main.js, which is waiting on a network fetch that usually, but
     * not always, lands later. `register` is idempotent by design.
     */
    function toolShortcut(toolName) {
        const link = toolLink(toolName);
        if (!link) return "";
        try {
            window.PlexoraShortcuts?.register?.(link);
        } catch (error) {
            console.error("toolLoader: printing the shortcut failed", error);
        }
        return link.querySelector?.(".nav-item-key")?.textContent?.trim?.() || "";
    }

    /**
     * Which of viewer.css's card hues this tool draws, decided once per session.
     *
     * Hashed from the tool's NAME rather than handed out in load order, so a
     * plugin keeps the same colour between sessions instead of changing with
     * whatever the user happened to open first. Core names no plugin here: a
     * hand-picked colour for the four plugins that ship would be a look a
     * third-party plugin could not get, which is the thing the plugin API exists
     * to prevent.
     *
     * Hashing ALONE is not enough, and this is the part worth keeping. Four
     * names into eight slots collide better than half the time -- FNV-1a puts
     * three of the four bundled plugins on the same slot -- and two identical
     * edges is the one outcome that makes the whole feature pointless. So the
     * hash only picks a PREFERENCE and the walk guarantees distinctness while
     * fewer than nine tools have been opened. viewer.css orders its hues so each
     * step of that walk is a long jump around the wheel.
     *
     * `>>> 0` because Math.imul returns a SIGNED 32-bit int: a negative hash
     * would produce a negative slot, which matches no rule and leaves the card
     * on the default hue.
     */
    function accentSlot(toolName) {
        if (accentByTool.has(toolName)) return accentByTool.get(toolName);
        let hash = 2166136261;
        for (let i = 0; i < toolName.length; i++) {
            hash = Math.imul(hash ^ toolName.charCodeAt(i), 16777619);
        }
        const preferred = (hash >>> 0) % ACCENT_SLOTS;
        const taken = new Set(accentByTool.values());
        let slot = preferred + 1;
        for (let step = 0; step < ACCENT_SLOTS; step++) {
            const candidate = ((preferred + step) % ACCENT_SLOTS) + 1;
            if (!taken.has(candidate)) {
                slot = candidate;
                break;
            }
        }
        accentByTool.set(toolName, slot);
        return slot;
    }


    /**
     * One tool's card: a grip, a collapse chevron, the tool's name and the key
     * that opens it, an eye and a remove button, over the panel the plugin
     * rendered. A plugin's own header actions join that row later, through
     * liftExtras() -- they cannot be handed in here, because on the lazy path
     * the card is built before the fragment they arrive in.
     *
     * Built by views/cardList.js, which the Layer Manager builds its cards with
     * too -- one grip, one eye, one rule about which way the stack reads. What
     * stays here is what is specific to a TOOL: the accent slot, and what each
     * control does.
     *
     * The panel is wrapped, never re-parented later: collapsing is a class on
     * the card, so the controller's element handles -- taken once at setup() --
     * stay valid for the life of the tool. That is what makes expanding instant
     * instead of a re-render.
     */
    function buildCard(toolName, mount) {
        // A tool that draws nothing gets no eye: there is nothing of its to
        // hide. Read off the definition, which for such a tool is always
        // registered before its card is built -- core's Rotate and Flip are on
        // every page (see pluginRegistry.js `hasLayer`).
        const drawsNothing = window.Plexora?.plugins?.get?.(toolName)?.hasLayer === false;
        return PlexoraCardList.buildCard({
            prefix: "tool-card",
            attr: CARD_ATTR,
            key: toolName,
            label: toolLabel(toolName),
            hint: toolShortcut(toolName),
            body: mount,
            // An attribute rather than an inline style, so every colour stays in
            // viewer.css and this decides only WHICH one.
            attrs: { [ACCENT_ATTR]: String(accentSlot(toolName)) },
            titles: {
                collapse: "Collapse or expand this panel",
                eye: "Show or hide this tool's layer",
                remove: "Remove this tool",
            },
            onCollapse: () => setToolCollapsed(toolName, !loadedTools.get(toolName)?.collapsed),
            // Selecting a card is what moves the shared controls onto it -- and,
            // being the single-active path, folds the previous one away.
            onSelect: () => show(toolName),
            onToggle: drawsNothing
                ? null
                : () => setToolVisible(toolName, !loadedTools.get(toolName)?.visible),
            onRemove: () => removeTool(toolName),
        });
    }

    function cardFor(toolName) {
        const slot = document.getElementById(CARD_SLOT);
        return slot?.querySelector?.(`[${CARD_ATTR}="${toolName}"]`) || null;
    }

    /**
     * A plugin's own header actions, moved out of its panel and into its card.
     *
     * A panel used to open with a heading of its own -- an icon, the tool's
     * name, and an X -- directly under a card header carrying the same name and
     * an X of its own. Two titles and two closes for one tool, in a 300px
     * column. The heading is gone; what was beside it and is NOT duplicated --
     * ROI's import/export, gating's CSV pair -- comes up here instead, which is
     * the same bargain the layer cards already strike with `data-layer-extras`
     * (see views/layerSections.js). Anything in the header stays reachable
     * while the card is folded, which is the point for an action that acts on
     * the whole tool rather than on something in the panel.
     *
     * MOVED, never rebuilt: each plugin's controller takes its element handles
     * once at setup(), and a node that changes parent keeps working while a
     * node re-rendered under a live controller leaves every handle pointing at
     * something no longer on the page -- and nothing reports that.
     */
    function liftExtras(toolName, mount) {
        const staged = mount?.querySelector?.(`[${EXTRAS_ATTR}]`);
        if (!staged) return;
        const header = cardFor(toolName)?.querySelector?.(".tool-card-header");
        if (!header) return;
        extrasSlot(header).appendChild(staged);
    }

    /** The header's `.tool-card-extras` row, created the first time it is asked for. */
    function extrasSlot(header) {
        let slot = header.querySelector(".tool-card-extras");
        if (!slot) {
            slot = document.createElement("div");
            slot.className = "tool-card-extras";
            // Before the eye, so the row reads name-then-controls and the two
            // controls every card has stay where they are on every card. A tool
            // with no layer has no eye; the X is then what they come before.
            const before = header.querySelector(".tool-card-eye")
                || header.querySelector(".tool-card-remove");
            header.insertBefore(slot, before);
        }
        return slot;
    }

    /**
     * The `?` in a tool card's header, for a plugin whose definition carries a
     * `help` descriptor (see pluginRegistry.js). Core draws it and core opens
     * the modal, so every plugin's help looks and closes the same way and none
     * of them builds its own popover. A plugin with no `help` gets no `?`.
     *
     * Last in the extras row, next to the eye: the same muted glyph as the
     * header's other icons. A button, so the header's fold handler lets the
     * click through (cardList.js) and asking for help never folds the card.
     */
    function attachHelp(toolName) {
        const help = window.Plexora?.plugins?.get?.(toolName)?.help;
        if (!help || !help.summary) return;
        const header = cardFor(toolName)?.querySelector?.(".tool-card-header");
        if (!header || header.querySelector(".tool-card-help")) return;
        const label = toolLabel(toolName);
        const button = PlexoraCardList.iconButton(
            "tool-card-help", "About " + label, "fas fa-circle-question", (event) => {
                event?.stopPropagation?.();
                window.PlexoraPluginHelp?.open?.({
                    name: toolName, label, help, openKey: toolShortcut(toolName),
                });
            });
        button.setAttribute("aria-haspopup", "dialog");
        extrasSlot(header).appendChild(button);
    }

    /** One tool's wrapper inside one slot, created on demand. */
    function mountFor(slotId, toolName, create) {
        const slot = document.getElementById(slotId);
        if (!slot) return null;
        let mount = slot.querySelector?.(`[${MOUNT_ATTR}="${toolName}"]`) || null;
        if (!mount && create) {
            mount = document.createElement("div");
            mount.className = "tool-panel-mount";
            mount.setAttribute(MOUNT_ATTR, toolName);
            if (slotId === CARD_SLOT) {
                // At the TOP of the slot: the cards read downwards and the top
                // one is the topmost layer, so a tool the user just opened is
                // over everything already loaded.
                const card = buildCard(toolName, mount);
                // Held back while its placeholder is up: the panel's markup
                // lands long before its scripts have filled it in.
                if (pending.has(toolName)) card.classList.add(PENDING);
                if (slot.firstChild) slot.insertBefore(card, slot.firstChild);
                else slot.appendChild(card);
            } else {
                slot.appendChild(mount);
            }
        }
        return mount;
    }

    /**
     * Show every expanded tool's panel and hide the collapsed ones.
     *
     * A slot is hidden when nothing in it is showing, which is what the class on
     * the slot itself has always meant -- the server renders it that way for a
     * page opened with no tool. The card slot is the exception: a collapsed card
     * still shows its header, so that slot stays open for as long as it holds a
     * card at all.
     */
    function paint() {
        const slotIds = new Set();
        loadedTools.forEach((entry) => entry.slotIds.forEach((id) => slotIds.add(id)));

        slotIds.forEach((slotId) => {
            const slot = document.getElementById(slotId);
            if (!slot) return;
            const isCardSlot = slotId === CARD_SLOT;
            let showing = false;
            loadedTools.forEach((entry, name) => {
                if (!entry.slotIds.includes(slotId)) return;
                // In the card slot a panel shows unless its own card is folded.
                // In the off-screen legacy slot there are no cards, so only the
                // active tool's mount shows -- which is what it always did.
                const visible = isCardSlot
                    ? !entry.collapsed
                    : (name === activeToolName || isCoexisting(name));
                showing = showing || visible || isCardSlot;
                const mount = mountFor(slotId, name);
                if (mount) mount.classList.toggle(HIDDEN, !visible);
            });
            slot.classList.toggle(HIDDEN, !showing);
        });
        paintCards();
        rememberTool();
    }

    /**
     * Keep `?tool=` in step with what is on screen, so A RELOAD KEEPS THE TOOL.
     *
     * `?tool=roi` has always been honoured on the way IN -- page_routes.py
     * renders that tool's panel server-side and registerLoaded() adopts it --
     * but nothing ever wrote the parameter back out. A tool opened from the
     * Tools menu therefore lived entirely in this module's memory: reload, and
     * the address bar still said the plain viewer, so the server rendered the
     * plain viewer and the panel the user had been working in was simply gone.
     * The one path that did survive a refresh was a link somebody had
     * bookmarked, which is the case nobody is in.
     *
     * `replaceState`, never `pushState`: opening a tool is not a place to go
     * Back to, and one entry per card click would bury the page the user
     * actually arrived from.
     */
    function rememberTool() {
        if (typeof window === "undefined") return;
        if (typeof window.history?.replaceState !== "function") return;
        // Only while the viewer is the page on screen -- see homePath.
        if (window.location.pathname !== homePath) return;
        const url = new URL(window.location.href);
        const wanted = activeToolName || "";
        if ((url.searchParams.get("tool") || "") === wanted) return;
        if (wanted) url.searchParams.set("tool", wanted);
        else url.searchParams.delete("tool");
        // The router reads `state.plexora` on popstate, so the state object is
        // carried across rather than replaced with null.
        window.history.replaceState(
            window.history.state, "", url.pathname + url.search + url.hash);
    }

    /**
     * The card headers: which is folded, which is selected, which layer is off.
     *
     * Three classes and nothing else -- the chevron's direction and which of the
     * eye's two glyphs shows both hang off these in CSS, so there is no glyph
     * here to keep in step and no way for the icons to drift out of it.
     */
    function paintCards() {
        loadedTools.forEach((entry, name) => {
            const card = cardFor(name);
            if (!card) return;
            card.classList.toggle("is-collapsed", Boolean(entry.collapsed));
            // Both halves of a coexisting pair read as selected: only one of
            // them owns the shared controls, but the user opened them together
            // and one greyed-out card would look like something had failed.
            card.classList.toggle("is-active",
                name === activeToolName || isCoexisting(name));
            card.classList.toggle("is-layer-off", !entry.visible);
        });
        paintMenuRows();
    }

    /**
     * Mark the Tools-menu rows whose tool is on screen.
     *
     * The row is a toggle, so the menu has to say which way round it is:
     * without this, picking a row for something already open looks like the row
     * failed rather than like it closed. main.css draws it -- one class, and no
     * glyph here to keep in step, for the same reason the cards carry classes
     * rather than icons.
     *
     * Over EVERY row rather than the loaded ones, so a tool that has just been
     * removed loses its mark too.
     */
    function paintMenuRows() {
        const links = document.querySelectorAll?.("a[data-tool]") || [];
        links.forEach((link) => {
            link.classList.toggle("is-open", isOpen(link.dataset?.tool));
        });
        // The viewer's launcher buttons (Plugin.launcher) read as pressed
        // while their tool is open: the same toggle, said on the image.
        const launchers = document.querySelectorAll?.("#viewer_tool_launchers [data-tool]") || [];
        launchers.forEach((button) => {
            button.setAttribute?.("aria-pressed", isOpen(button.dataset?.tool) ? "true" : "false");
        });
    }

    /**
     * Sidebar order is layer order, and the top card is the top layer.
     *
     * Core stacks bottom-first, so the DOM order is reversed on the way out
     * rather than the cards being built upside down -- a list whose first row is
     * the bottom of the picture reads backwards to everyone.
     */
    function syncLayerOrder() {
        const slot = document.getElementById(CARD_SLOT);
        if (!slot?.children) return;
        const names = PlexoraCardList.orderFromSlot(
            slot, CARD_ATTR, (name) => loadedTools.has(name));
        try {
            window.__plexora?.setToolLayerOrder?.(names);
        } catch (error) {
            console.error("toolLoader: setToolLayerOrder() failed", error);
        }
    }

    /** Drag-to-restack, on the same vendored library the column classifier uses
     *  (columnClassifier.js). Handle-only, so a click anywhere else in the
     *  header still reaches the button it landed on. */
    function ensureSortable() {
        const slot = document.getElementById(CARD_SLOT);
        if (!slot || sortable) return;
        sortable = PlexoraCardList.ensureSortable(slot, {
            handle: ".tool-card-grip",
            draggable: ".tool-card",
            onSort: syncLayerOrder,
        });
    }

    /**
     * Push one tool's on/off state everywhere it has to land.
     *
     * Core switches the cell layer for a plugin that has one; a tool that draws
     * its own overlay (ROI) has nothing for core to switch, so its controller is
     * told directly. Without the second half the eye on ROI's card would be a
     * button that does nothing.
     */
    function applyToolVisible(toolName, on) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        entry.visible = Boolean(on);
        try {
            window.__plexora?.setToolLayerVisible?.(toolName, entry.visible);
        } catch (error) {
            console.error("toolLoader: setToolLayerVisible() failed", error);
        }
        try {
            entry.sidebarController?.onVisibilityChange?.(entry.visible);
        } catch (error) {
            console.error("toolLoader: onVisibilityChange() failed", error);
        }
    }

    /**
     * The card's eye. Unlike every other path that changes visibility, this one
     * is a DECISION, and it is recorded as one.
     *
     * `pinned` is what stops the single-active default from undoing a stack the
     * user built on purpose. Opening a tool turns the previous one's layer off,
     * which is right the first time -- but once somebody has explicitly put a
     * second layer back on to compare the two, clicking between their cards must
     * stop taking it away again. Same shape as a layer's `userMode`: an
     * automatic choice fills a gap, an explicit one is kept.
     */
    function setToolVisible(toolName, on) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        entry.pinned = Boolean(on);
        if (entry.visible === Boolean(on)) return;
        applyToolVisible(toolName, on);
        paintCards();
    }

    function setToolCollapsed(toolName, collapsed) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        entry.collapsed = Boolean(collapsed);
        if (!entry.collapsed) collapseOthersFor(toolName);
        paint();
    }

    /**
     * ONE CARD OPEN AT A TIME, ACROSS BOTH OF THE SIDEBAR'S LISTS.
     *
     * This half folds the other tools and hands the layer cards to the module
     * that owns them. layerManager does the mirror of it when one of ITS cards
     * opens, and neither calls back into the other -- `collapseAll` and
     * `collapseAllCards` are deliberately silent about the far list, or the
     * two would fold each other back and forth forever.
     *
     * A coexisting pair is the one exception, and it is the same exception
     * `collapseForNewTool` already makes: the two halves were opened together
     * on purpose and closing one of them here would undo that.
     */
    function collapseOthersFor(toolName) {
        loadedTools.forEach((other, name) => {
            if (name === toolName || coexistPair?.has(name)) return;
            other.collapsed = true;
        });
        try {
            window.PlexoraLayerManager?.collapseAll?.();
        } catch (error) {
            console.error("toolLoader: folding the layer cards failed", error);
        }
    }

    /** Fold every tool card but the active tool's. layerManager's half of the
     *  rule above calls this when a layer card opens. The active tool stays
     *  open: its layer is on the image being edited, and a channel added for
     *  context is only useful with the tool's controls still in reach (opening
     *  the Image card to add one used to hide the gate being set). Repaints
     *  only if something actually moved, so opening a layer card with no tools
     *  loaded costs nothing. */
    function collapseAllCards() {
        let moved = false;
        loadedTools.forEach((entry, name) => {
            if (entry.collapsed) return;
            if (name === activeToolName || isCoexisting(name)) return;
            entry.collapsed = true;
            moved = true;
        });
        if (moved) paint();
    }

    /** Put one tool back to LOADED: folded away, no longer drawing unless the
     *  user pinned it, and told so anything it hung outside its own panel --
     *  canvas handlers, document shortcuts -- stands down with it. */
    function fold(toolName) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        entry.collapsed = true;
        if (!entry.pinned) applyToolVisible(toolName, false);
        globalThis.PlexoraTelemetry?.tool("fold", toolName);
        try {
            entry.sidebarController?.onHide?.();
        } catch (error) {
            reportFailure(error, "hide", toolName, "toolLoader: onHide() failed");
        }
    }

    /** Log a failure the way this file always has, and fingerprint it for
     *  optional telemetry (services/errors.js) -- the message is never counted. */
    function reportFailure(error, action, toolName, message) {
        if (globalThis.PlexoraErrors) {
            globalThis.PlexoraErrors.report(error, { component: "tool_loader", action,
                                                 plugin: toolName, message });
        } else {
            console.error(message, error);
        }
    }

    /**
     * Fold the rest of the sidebar away for a tool that has just arrived.
     *
     * A newly loaded card lands at the BOTTOM of a stack that may already be
     * several panels and the whole channel list tall, so on a laptop the thing
     * the user just asked for opens below the fold and the click looks like it
     * did nothing. Folding its neighbours is what brings it on screen.
     *
     * Only on a tool's FIRST load, which is why this sits here and not in
     * show(): reopening a tool that is already loaded is a switch between panels
     * the user has since arranged by hand, and re-folding their channel list on
     * every switch would be taking that arrangement away from them again and
     * again. standDown() already handles what the OUTGOING tool does on a
     * switch, and it is the only thing that should.
     *
     * Cards only -- `collapsed`, not fold(). Which layers are drawn is
     * standDown()'s business and stays its business; this is a tidy-up of the
     * sidebar, and a tool whose layer the user pinned with the eye keeps drawing
     * with its card shut, exactly as it does when folded by hand.
     *
     * Both halves of a coexisting pair are spared, for the same reason
     * standDown() spares them: the pairing is an explicit arrangement and it
     * outranks the tidy-up.
     *
     * And nothing happens at all for a tool that puts nothing IN the sidebar.
     * Figure Builder declares `panels={}` -- its controls are a dock over the
     * image and its canvas has its own page -- so there is no card to make room
     * for, and folding the user's channel list to reveal it would clear a space
     * that stays empty. Keyed on the tool having no slots rather than on its
     * name: any future page-only plugin is then covered by construction.
     */
    function collapseForNewTool(toolName) {
        if (!loadedTools.get(toolName)?.slotIds?.length) return;
        loadedTools.forEach((entry, name) => {
            if (name === toolName || coexistPair?.has(name)) return;
            entry.collapsed = true;
        });
        // Core's own controls, which know nothing about tools -- reached
        // through the same bridge the rest of this module uses, and guarded
        // the same way, because an RGB image has no layer stack to fold. What
        // this folds is the BASE IMAGE LAYER's card, which is where the
        // channels and the brightfield adjustments live.
        try {
            window.__plexora?.viewerSidebar?.setChannelSectionCollapsed?.(true);
        } catch (error) {
            console.error("toolLoader: collapsing the channel section failed", error);
        }
    }

    /**
     * Stand the selected tool down, unless it is the one being opened.
     *
     * Called before another tool is shown rather than when its own close button
     * is pressed, so a tool never has to know it was switched away from.
     *
     * Single-active by default: the outgoing tool folds up AND its layer goes
     * off, so opening a second tool shows one picture rather than two stacked
     * ones nobody asked to compare. It stays LOADED -- its data, its colours and
     * its panel are all still there -- so turning it back on is one click.
     *
     * Unless the user has pinned it with the eye, which is the one thing that
     * outranks the default -- see setToolVisible -- or the outgoing tool is
     * half of a coexisting pair, which is the other.
     */
    function standDown(except) {
        if (!activeToolName || activeToolName === except) return;
        const previous = activeToolName;
        // Moving the selection between the two halves of a coexisting pair is
        // not a switch away from anything: both cards stay open and both layers
        // stay drawn, and only which one the shared controls point at changes.
        if (except && isCoexisting(previous) && coexistPair.has(except)) return;
        // A third tool does end the arrangement, and it folds BOTH halves --
        // otherwise the exception outlives the pairing that justified it and the
        // user is left with a stray layer nobody asked to keep.
        const partner = pairPartner(previous);
        coexistPair = null;
        activeToolName = null;
        fold(previous);
        if (partner) fold(partner);
    }

    function show(toolName) {
        standDown(toolName);
        const entry = loadedTools.get(toolName);
        if (entry) {
            entry.collapsed = false;
            // A tool opened from the Tools menu, a shortcut or its own title
            // arrives through here rather than through `setToolCollapsed`, and
            // it is just as much a card opening.
            collapseOthersFor(toolName);
            applyToolVisible(toolName, true);
        }
        activeToolName = toolName;
        paint();
        syncLayerOrder();
        // Before onShow(), not after: a controller that re-applies its cell
        // colours there is talking to controls that have to be pointing at this
        // tool already, and core's own Cells control has to have adopted this
        // layer's mode before the panel reads it back. See main.js's
        // setActiveTool.
        try {
            window.__plexora?.setActiveTool?.(toolName);
        } catch (error) {
            console.error("toolLoader: setActiveTool() failed", error);
        }
        if (entry) globalThis.PlexoraTelemetry?.tool("open", toolName);
        try {
            loadedTools.get(toolName)?.sidebarController?.onShow?.();
        } catch (error) {
            reportFailure(error, "show", toolName, "toolLoader: onShow() failed");
        }
        // After onShow, so a listener finds the panel built: a tutorial
        // offered on a tool's first open, or one waiting for it to open
        // (services/tutorials.js), reads the card as the user sees it.
        if (typeof CustomEvent === "function") {
            window.dispatchEvent(new CustomEvent("plexora:tool-shown", { detail: { name: toolName } }));
        }
    }

    //: The path of a script's address, its `?v=` left out: a file the page
    //: already has under another tag is the same classic script, and running
    //: it twice only throws "Identifier ... has already been declared".
    function scriptPath(src) {
        try {
            return new URL(src, document.baseURI).pathname;
        } catch (error) {
            return String(src).split("?")[0];
        }
    }

    function hasScript(src) {
        const path = scriptPath(src);
        for (const script of document.querySelectorAll("script[src]")) {
            const src = script.src || (script.getAttribute && script.getAttribute("src"));
            if (src && scriptPath(src) === path) return true;
        }
        return false;
    }

    function loadScript(src) {
        if (hasScript(src)) return Promise.resolve();
        return new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.src = src;
            // In the order inserted, whatever order they arrive in: a
            // plugin's files are fetched together and still run in turn.
            script.async = false;
            script.onload = () => resolve();
            script.onerror = () => reject(new Error(`toolLoader: failed to load ${src}`));
            document.head.appendChild(script);
        });
    }

    //: A plugin's scripts fetched together and run in the order given. They
    //: used to be fetched one after another -- Figure Builder's 34 were 34
    //: round trips in a row.
    function loadScripts(sources) {
        return Promise.all((sources || []).map(loadScript));
    }

    function loadStyle(href) {
        if (document.querySelector(`link[rel="stylesheet"][href="${href}"]`)) return Promise.resolve();
        return new Promise((resolve) => {
            const link = document.createElement("link");
            link.rel = "stylesheet";
            link.href = href;
            // Resolves either way, unlike loadScript: a plugin whose stylesheet
            // is missing still works, so refusing to open it would turn a
            // cosmetic fault into a broken tool. The console line is what says
            // an unstyled panel was not intended.
            link.onload = () => resolve();
            link.onerror = () => {
                console.error(`toolLoader: failed to load ${href}`);
                resolve();
            };
            document.head.appendChild(link);
        });
    }

    /**
     * Fetch, inject and activate one tool, WITHOUT showing it.
     *
     * Extracted from openTool so a restore can load several tools and arrange
     * them once. Going through openTool for each would mean a show() each, and
     * show() stands the previous tool down, folds every other card and folds
     * the Layers list -- N times over, ending in a state the public setters
     * cannot even express (setToolVisible also PINS, because it is the eye and
     * the eye is a decision; setToolCollapsed(name, false) re-folds the rest).
     * See restore().
     *
     * @param options.quiet a restore rather than a click. Two differences, both
     *   because nobody asked for THIS tool at THIS moment: a missing
     *   requirement is reported rather than opening the modal that asks for it
     *   (the user asked to change sample, not to fill in a column name), and a
     *   redirect is reported rather than navigating away from the sample they
     *   have just arrived at.
     * @param options.started the caller is already downstream of
     *   `__plexoraReady`. See the wait below -- it is a deadlock when set.
     * @returns {loaded: true} or {skipped: "<why>"}.
     */
    /** Milliseconds, from wherever this runs (the node probes have no `performance`). */
    function clock() {
        return typeof performance !== "undefined" ? performance.now() : Date.now();
    }

    /**
     * Load a tool's panel, styles and scripts and activate its client.
     *
     * Timed for optional telemetry: how long a tool took to load, and -- by a
     * word, never a message -- why one did not.
     */
    async function loadTool(toolName, options = {}) {
        const started = clock();
        const stage = { at: "panel" };
        let outcome;
        try {
            outcome = await loadToolUntimed(toolName, options, stage);
        } catch (error) {
            globalThis.PlexoraTelemetry?.tool("load_failed", toolName, { why: stage.at });
            reportFailure(error, "load", toolName, `toolLoader: loading ${toolName} failed`);
            throw error;
        }
        const telemetry = globalThis.PlexoraTelemetry;
        if (telemetry && outcome?.loaded) {
            telemetry.toolLoad(toolName, clock() - started);
        } else if (telemetry && outcome?.skipped) {
            const why = outcome.skipped === "redirected" ? "redirect"
                : (outcome.skipped === "declined" || String(outcome.skipped).startsWith("needs"))
                    ? "needs" : "other";
            telemetry.tool("load_failed", toolName, { why });
        }
        return outcome;
    }

    async function loadToolUntimed(toolName, options, stage) {
        const datasource = window.flaskVariables?.datasource;
        const baseUrl = window.PLEXORA_BASE_URL || "";
        const response = await fetch(`${baseUrl}/${datasource}/tools/${toolName}/panel`);
        const payload = await response.json();

        if (payload.answered_from && !options.quiet) {
            // This sample's table was set up from another sample in its
            // dataset with the same columns (dataset_answers.py) rather than
            // asked about again. Said once, so a table that differs is caught.
            window.PlexoraToast?.show({
                title: `Table set up like ${payload.answered_from}`,
                note: "Same columns, same dataset. If this table differs, change it "
                      + "in the sample's settings.",
            });
        }

        if (payload.needs) {
            // The tool is installed and compatible but the project is
            // missing something it declared. Ask for exactly that, then
            // re-enter -- navigating away to collect a column name would
            // tear down and rebuild the whole viewer to answer one
            // question, which is the reason this lazy path exists.
            if (options.quiet) {
                // The requirements still open, by key (`features`, `role:x`) --
                // not the form's own fields, which name what the modal is
                // built from rather than what is missing.
                const keys = [...(payload.needs.missing || []), ...(payload.needs.confirm || [])]
                    .map((requirement) => requirement.key).filter(Boolean);
                return { skipped: keys.length ? `needs ${keys.join(", ")}` : "needs more setup",
                    needs: keys };
            }
            const satisfied = await window.PlexoraRequirements.collect(
                datasource, payload.needs);
            if (!satisfied) return { skipped: "declined" };
            return loadToolUntimed(toolName, options, stage);
        }

        if (payload.locked) {
            // A Pro tool on a Free (or lapsed) licence. The page does not
            // offer one (plugins.unlocked), so this is a stale link or a
            // licence that lapsed while the page was open: the server sent
            // nothing to mount, and the viewer stays exactly as it was.
            console.warn(`toolLoader: ${toolName} is not included in this licence`);
            return { skipped: "locked" };
        }

        if (payload.redirect) {
            // Unknown datasource or an uninstalled tool -- the server has
            // decided where to send us.
            if (options.quiet) return { skipped: "not offered for this sample" };
            PlexoraRouter.go(payload.redirect);
            return { skipped: "redirected" };
        }

        // Stylesheets before the markup, and awaited: the fragments below
        // are shown as soon as their slots are unhidden, and a plugin's own
        // CSS is the only thing that styles them. Skipping this is what
        // made gating's panels render raw -- the file input as a bare
        // "Choose File", the download panel with no surface -- whenever the
        // tool was opened from the Tools menu rather than loaded with
        // ?tool=..., which is the path base.html covers.
        await Promise.all((payload.styles || []).map(loadStyle));

        const slotIds = Object.keys(payload.fragments || {});
        slotIds.forEach((slotId) => {
            // Into this tool's own mount, never the slot: the slot is shared
            // and writing the whole of it destroys any other tool's panel.
            const mount = mountFor(slotId, toolName, true);
            if (!mount) return;
            mount.innerHTML = payload.fragments[slotId];
            // After the markup, not before: the card exists from the moment
            // the mount does, but what it lifts arrives with the fragment.
            if (slotId === CARD_SLOT) liftExtras(toolName, mount);
        });

        stage.at = "script";
        await loadScripts(payload.scripts);
        stage.at = "other";

        // main.js runs before any tool can be opened (deferred, but earlier in
        // document order isn't guaranteed here -- this script loads first --
        // so wait on its own readiness promise rather than assuming it's done).
        //
        // A RESTORE IS THE ONE CALLER THAT MUST NOT WAIT. It runs from main.js's
        // own readiness continuation, so awaiting the same promise there is a
        // promise waiting on itself: the boot never finishes, the spinner never
        // stops, and no tool ever opens. `started` is the caller saying it is
        // already past that point.
        if (!options.started) await window.__plexoraReady;
        const moduleDef = window.Plexora?.plugins?.get(toolName);
        if (!moduleDef || !window.__plexora?.activatePlugin) {
            return { skipped: "did not register a client" };
        }
        const { sidebarController } = await window.__plexora.activatePlugin(moduleDef);
        attachHelp(toolName);

        loadedTools.set(toolName, {
            slotIds,
            sidebarController,
            visible: true,
            collapsed: false,
            pinned: false,
        });
        ensureSortable();
        return { loaded: true };
    }

    /**
     * Open a tool from the Tools menu (or its chord, or the agent bridge).
     *
     * @param options passed to loadTool -- the agent bridge sends
     *   `{quiet: true}`, because a remote caller cannot answer the
     *   requirements dialog a missing column would otherwise put up.
     * @returns loadTool's outcome: `{loaded: true}` (also for a tool that was
     *   already loaded and has just been brought back) or `{skipped: why}`.
     *   A second open while the first is still loading gets the first's.
     */
    async function openTool(toolName, linkEl, options = {}) {
        return once(toolName, () => openToolOnce(toolName, linkEl, options));
    }

    //: Loads in flight, by tool: the promise the first caller was given.
    //: Nothing is in `loadedTools` until a load has finished, so without this
    //: a second press of the shortcut, a double click or the agent's open_tool
    //: arriving mid-load fetched the panel again, lifted its header actions
    //: again and activated the plugin a second time.
    const opening = new Map();

    function once(toolName, start) {
        const inFlight = opening.get(toolName);
        if (inFlight) return inFlight;
        const promise = start().finally(() => {
            if (opening.get(toolName) === promise) opening.delete(toolName);
        });
        opening.set(toolName, promise);
        return promise;
    }

    async function openToolOnce(toolName, linkEl, options) {
        if (loadedTools.has(toolName)) {
            show(toolName);
            if (!options.quiet) reveal(toolName);
            return { loaded: true };
        }

        linkEl?.classList.add("tool-loading");
        const placeholder = showPlaceholder(toolName);
        let outcome = null;
        try {
            outcome = await loadTool(toolName, options);
            if (!outcome.loaded) return outcome;
            collapseForNewTool(toolName);
            show(toolName);
            if (!options.quiet) reveal(toolName);
            return outcome;
        } finally {
            linkEl?.classList.remove("tool-loading");
            placeholder?.done(Boolean(outcome?.loaded));
        }
    }

    /**
     * A tool someone opened, brought into sight: a collapsed sidebar opens
     * and the card scrolls into view. Without it a card that lands in a
     * closed sidebar, or below the fold, reads as a click that did nothing.
     * Not for a quiet open (the agent bridge's), which leaves the layout to
     * the user.
     */
    function reveal(toolName) {
        document.getElementById?.("bodyDiv")?.classList?.remove("sidebar-collapsed");
        cardFor(toolName)?.scrollIntoView?.({ block: "nearest" });
    }

    /**
     * A card that stands in for a tool while it loads.
     *
     * The first open of a tool fetches its panel, its scripts and whatever it
     * has saved -- for ROI, every region, validated on the server -- and only
     * then shows anything. Seconds with nothing on screen but a dimmed menu
     * row read as a click that did not take. The placeholder is up at once,
     * where the card will be, in the card's own colour, and the real card
     * replaces it when it is ready; the real card is built underneath it
     * hidden (mountFor), because its markup arrives before it works.
     *
     * Not a card in `loadedTools`: nothing is loaded yet, and paint() and the
     * snapshot must not see one.
     */
    function showPlaceholder(toolName) {
        // A courtesy, so it bows out wherever the page cannot hold it -- the
        // probes' stand-in DOM among them -- rather than costing the open.
        const slot = document.getElementById(CARD_SLOT);
        if (!slot || typeof slot.classList?.contains !== "function"
            || typeof slot.insertBefore !== "function") return null;
        pending.add(toolName);
        const wasHidden = slot.classList.contains(HIDDEN);

        const card = document.createElement("section");
        card.className = "tool-card tool-card-skeleton is-active";
        card.setAttribute(ACCENT_ATTR, String(accentSlot(toolName)));
        card.setAttribute("aria-busy", "true");
        card.setAttribute("aria-label", `Loading ${toolLabel(toolName)}`);
        const header = document.createElement("div");
        header.className = "tool-card-header";
        const name = document.createElement("span");
        name.className = "tool-card-skeleton-title";
        name.textContent = toolLabel(toolName);
        header.appendChild(name);
        const body = document.createElement("div");
        body.className = "tool-card-skeleton-body";
        body.setAttribute("aria-hidden", "true");
        // The rough shape of a panel: a row of tool buttons, a heading, rows.
        body.innerHTML = '<div class="skeleton-tools">'
            + '<span></span><span></span><span></span><span></span><span></span></div>'
            + '<span class="skeleton-bar is-short"></span>'
            + '<span class="skeleton-bar"></span><span class="skeleton-bar"></span>'
            + '<span class="skeleton-bar is-medium"></span>';
        card.appendChild(header);
        card.appendChild(body);
        slot.insertBefore(card, slot.firstChild);
        slot.classList.remove(HIDDEN);

        return {
            done(loaded) {
                pending.delete(toolName);
                card.parentNode?.removeChild(card);
                cardFor(toolName)?.classList.remove(PENDING);
                // A tool that did not open leaves the column as it found it.
                if (!loaded && wasHidden && !slot.querySelector(`[${CARD_ATTR}]`)) {
                    slot.classList.add(HIDDEN);
                }
            },
        };
    }

    /**
     * Everything a sibling sample needs to put this sidebar back.
     *
     * CARD order, not registration order: the cards ARE the layer order, so a
     * restore that rebuilt them in whatever order they happened to be opened
     * would silently restack the picture.
     */
    function snapshot() {
        const slot = document.getElementById(CARD_SLOT);
        const ordered = slot && window.PlexoraCardList
            ? PlexoraCardList.orderFromSlot(slot, CARD_ATTR, (name) => loadedTools.has(name))
            : Array.from(loadedTools.keys());
        const seen = new Set(ordered);
        // A tool with no card is still a loaded tool and still worth
        // reopening -- Figure Builder declares no sidebar panel at all,
        // because its controls are a dock over the image.
        loadedTools.forEach((entry, name) => { if (!seen.has(name)) ordered.push(name); });
        return {
            active: activeToolName,
            pair: coexistPair ? Array.from(coexistPair) : null,
            loaded: ordered.map((name) => {
                const entry = loadedTools.get(name);
                return {
                    name,
                    visible: Boolean(entry && entry.visible),
                    collapsed: Boolean(entry && entry.collapsed),
                    pinned: Boolean(entry && entry.pinned),
                };
            }),
        };
    }

    /**
     * Put the sidebar back the way a sibling sample had it.
     *
     * Tools that CAN open here are opened; the ones that cannot are reported
     * rather than forced. A sample with no feature table legitimately has no
     * Thresholding, and being asked to supply one on arrival is not what
     * "next sample" means.
     *
     * The active tool is usually already here -- it rode in on `?tool=`, was
     * rendered server-side and adopted by registerLoaded -- so it is not
     * re-fetched. Everything else is. Then the arrangement is written onto the
     * entries DIRECTLY and ONE show() runs at the end; see loadTool for why
     * not one per tool.
     *
     * @returns {skipped: [...]} lines fit to show somebody.
     */
    async function restore(state, options = {}) {
        const skipped = [];
        if (!state || !Array.isArray(state.loaded)) return { skipped };
        const wanted = state.loaded.filter((entry) => entry && entry.name);

        for (const entry of wanted) {
            if (loadedTools.has(entry.name)) continue;
            try {
                // Through `once`, so a restore and a user's open of the same
                // tool share one load rather than racing two.
                const outcome = await once(entry.name, () => loadTool(entry.name,
                    { quiet: true, started: options.started }));
                if (outcome.skipped) {
                    skipped.push(`${toolLabel(entry.name)}: ${outcome.skipped}`);
                }
            } catch (error) {
                console.error(`toolLoader: could not restore "${entry.name}"`, error);
                skipped.push(`${toolLabel(entry.name)}: could not be opened here`);
            }
        }

        // The arrangement, written onto the entries rather than pushed through
        // the setters -- see loadTool's header for why those two are right for
        // a click and wrong for reinstating a whole arrangement at once.
        wanted.forEach((entry) => {
            const record = loadedTools.get(entry.name);
            if (!record) return;
            record.collapsed = Boolean(entry.collapsed);
            record.pinned = Boolean(entry.pinned);
            applyToolVisible(entry.name, entry.visible);
        });

        const pair = Array.isArray(state.pair)
            ? state.pair.filter((name) => loadedTools.has(name)) : [];
        coexistPair = pair.length === 2 ? new Set(pair) : null;

        // One show(), last, for the tool the shared controls should point at.
        // It is also what paints, re-syncs the layer order and calls onShow().
        if (state.active && loadedTools.has(state.active)) {
            show(state.active);
        } else {
            if (state.active) {
                skipped.push(`${toolLabel(state.active)}: not available on this sample`);
            }
            paint();
        }
        return { skipped };
    }

    /**
     * Open `toolName` alongside `anchorToolName` rather than in place of it.
     *
     * Single-active is the right default for tools that are alternative views of
     * one picture, but Cell Explorer and ROI are not alternatives: the ROI
     * composition card only means anything while the metadata overlay it
     * summarises is still drawn underneath. Rather than weaken standDown() for
     * everyone, the exception is a named pair that only this entry point can
     * form -- opening ROI from the Tools menu still behaves exactly as before.
     *
     * The pair is set BEFORE openTool(), because openTool() reaches show() ->
     * standDown() synchronously on the already-loaded path, and standDown() is
     * the call the pair exists to short-circuit.
     */
    async function openToolAlongside(toolName, anchorToolName) {
        if (!toolName) return;
        if (!anchorToolName || anchorToolName === toolName
            || !loadedTools.has(anchorToolName)) {
            // Nothing to ride along with -- an ordinary open.
            return openTool(toolName);
        }
        if (activeToolName !== anchorToolName) show(anchorToolName);
        const anchor = loadedTools.get(anchorToolName);
        if (anchor) anchor.collapsed = false;
        coexistPair = new Set([anchorToolName, toolName]);
        try {
            await openTool(toolName);
        } finally {
            // openTool() returns without loading anything on the redirect and
            // requirements-declined paths; there is no pair if the second half
            // never arrived.
            if (!loadedTools.has(toolName)) coexistPair = null;
            paint();
        }
    }

    /**
     * The panel's own close button: fold the card away and stop drawing, but
     * keep the tool loaded.
     *
     * Removing it outright is the card's X instead. A close that unloaded
     * everything would throw away a cached column and a rebuilt lookup table to
     * reclaim a strip of sidebar, and there would be no sign the tool had ever
     * been open.
     */
    function hideTool(toolName) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        // Explicit, so it clears the pin the same way the eye does -- a close
        // that left the layer drawing would be a button whose name is a lie.
        entry.pinned = false;
        const partner = pairPartner(toolName);
        if (partner) coexistPair = null;
        if (activeToolName === toolName) {
            standDown();
        } else {
            entry.collapsed = true;
            applyToolVisible(toolName, false);
        }
        // The surviving half of a pair becomes the sole selected tool. Without
        // this, closing ROI from its own panel would leave Cell Explorer
        // expanded but unselected, with the shared controls pointing at nothing.
        if (partner && loadedTools.has(partner) && activeToolName !== partner) {
            show(partner);
            return;
        }
        paint();
    }

    /**
     * Unload a tool: tear the plugin down, take its card and every one of its
     * mounts off the page, and forget it.
     *
     * Re-opening from the Tools menu afterwards goes the full way round again --
     * the script tags persist so loadScript no-ops, re-registering the same name
     * in the plugin registry is harmless, and a fresh instance and controller are
     * built. The mounts have to go from EVERY slot for that to work, including
     * the off-screen legacy one: a stale wrapper there is found by mountFor,
     * returned as if it were new, and the freshly fetched fragment is written
     * into markup the new controller never saw.
     */
    function removeTool(toolName) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        globalThis.PlexoraTelemetry?.tool("close", toolName);
        if (typeof CustomEvent === "function") {
            window.dispatchEvent(new CustomEvent("plexora:tool-hidden", { detail: { name: toolName } }));
        }
        // Read before the pair is dissolved: closing one half of a coexisting
        // pair has to leave the other one selected, not drop the selection to
        // nothing the way standDown() on its own would.
        const partner = pairPartner(toolName);
        // Only when this tool is IN the pair -- removing an unrelated third tool
        // has nothing to say about two others sharing the screen.
        if (partner) coexistPair = null;
        if (activeToolName === toolName) standDown();
        try {
            window.__plexora?.deactivatePlugin?.(toolName);
        } catch (error) {
            console.error("toolLoader: deactivatePlugin() failed", error);
        }
        entry.slotIds.forEach((slotId) => {
            const mount = mountFor(slotId, toolName);
            const card = slotId === CARD_SLOT ? cardFor(toolName) : null;
            detach(card || mount);
        });
        loadedTools.delete(toolName);
        if (partner && loadedTools.has(partner) && activeToolName !== partner) {
            show(partner);  //: paints and re-syncs layer order for us
            return;
        }
        paint();
        syncLayerOrder();
    }

    /**
     * Close a tool through whichever close it actually has.
     *
     * A tool with a card has two, and this is the CHEAP one: the panel's close,
     * which folds the card away and stops it drawing but keeps everything
     * loaded. The card's X is still the way to unload it outright. Throwing away
     * a cached column and a rebuilt lookup table on a keystroke somebody may
     * have pressed twice by accident is not something a toggle should be able to
     * do, and the folded card is what says the tool is one click from coming
     * back.
     *
     * A tool with NO card has neither, and there the PLUGIN says what closing
     * means. Figure Builder's own Close asks before discarding captures that are
     * not in a figure yet and then removes the plugin; going round it to
     * removeTool() here would skip the question and lose the work. Removing is
     * only the fallback for a card-less tool that offers no close of its own,
     * where there is otherwise nothing on screen to close at all.
     */
    function closeTool(toolName) {
        const entry = loadedTools.get(toolName);
        if (!entry) return;
        if (entry.slotIds.length) {
            hideTool(toolName);
            return;
        }
        if (!entry.sidebarController?.close) {
            removeTool(toolName);
            return;
        }
        try {
            entry.sidebarController.close();
        } catch (error) {
            console.error("toolLoader: close() failed", error);
        }
    }

    /** What a Tools-menu row does, and therefore what its shortcut does: open
     *  the tool, or close it if it is already on screen. */
    function toggleTool(toolName, linkEl) {
        if (isOpen(toolName)) closeTool(toolName);
        else openTool(toolName, linkEl);
    }

    /**
     * Wrap a server-rendered panel in the same per-tool mount and card the lazy
     * path creates, so both paths leave the slot in the same shape.
     *
     * Without this, a page opened with ?tool=gating has gating's markup sitting
     * loose in the slot; opening a second tool would append its card alongside
     * and `paint()` would have nothing to hide the first one by.
     */
    function adopt(slotId, toolName) {
        const slot = document.getElementById(slotId);
        if (!slot || !slot.appendChild) return;
        if (slot.querySelector?.(`[${MOUNT_ATTR}="${toolName}"]`)) return;
        const mount = document.createElement("div");
        mount.className = "tool-panel-mount";
        mount.setAttribute(MOUNT_ATTR, toolName);
        while (slot.firstChild) mount.appendChild(slot.firstChild);
        slot.appendChild(slotId === CARD_SLOT ? buildCard(toolName, mount) : mount);
        if (slotId === CARD_SLOT) liftExtras(toolName, mount);
    }

    // Called by main.js when a tool was already active at boot (a direct/bookmarked
    // ?tool=gating load rendered its panel server-side, not through openTool() above) --
    // without this, the close button's hideToolPanel() would find nothing to hide, and
    // a later Tools-menu click would re-fetch/re-activate a module that's already live.
    function registerLoaded(toolName, slotIds, sidebarController) {
        if (loadedTools.has(toolName)) return;
        // Only the slots the server actually filled. main.js works the list out
        // from `data-tool-mount`, which index.html stamps on EVERY slot with the
        // active tool's name -- so a plugin that declared one panel is still
        // named on all of them. Adopting an empty slot builds a card with
        // nothing in it: a header, a grip and an eye over a panel that does not
        // exist. A plugin whose controls live somewhere other than the sidebar
        // (figure_builder puts them on the image) is entitled to no card at all,
        // and this is what makes the boot path agree with the lazy one, which
        // only ever sees the slots the payload named.
        //
        // `children`, not `firstChild` or textContent: a server-rendered slot
        // with no panel in it still holds the template's whitespace, which is a
        // text node and would read as content.
        const filled = slotIds.filter(
            (slotId) => Boolean(document.getElementById(slotId)?.children?.length));
        filled.forEach((slotId) => adopt(slotId, toolName));
        attachHelp(toolName);
        loadedTools.set(toolName, {
            slotIds: filled,
            sidebarController,
            visible: true,
            collapsed: false,
            pinned: false,
        });
        ensureSortable();
        // Through show(), so this path is not a second, quieter version of the
        // menu one. A server-rendered panel is every bit as visible as a lazily
        // opened one and needs the same onShow(): ROI attaches its viewer-canvas
        // and document handlers there, so setting activeToolName directly gave
        // a ?tool=roi page a panel that looked right and a pen that drew
        // nothing -- no pointer handlers, no shortcuts, and no error to say so.
        show(toolName);
    }

    document.addEventListener("DOMContentLoaded", () => {
        document.querySelectorAll("a[data-tool]").forEach((link) => {
            link.addEventListener("click", (event) => {
                event.preventDefault();
                // A tool that is a page of its own (Plugin.page) is a place to
                // go, not a panel to open: the row's href is that page.
                if (link.dataset.toolPage) {
                    if (window.PlexoraRouter?.go) window.PlexoraRouter.go(link.href);
                    else window.location.assign(link.href);
                    return;
                }
                toggleTool(link.dataset.tool, link);
            });
        });
        // A launcher is a second way to press the Tools-menu row, so it hands
        // the row itself to toggleTool: whatever the row's click does -- the
        // lazy fetch, the requirements modal, the Pro explanation -- the
        // button does too.
        document.querySelectorAll("#viewer_tool_launchers [data-tool]").forEach((button) => {
            const shortcut = button.dataset.launcherShortcut;
            const format = window.PlexoraShortcuts?.format;
            if (shortcut && typeof format === "function") {
                button.title = `${button.getAttribute("aria-label")} (${format(shortcut)})`;
            }
            button.addEventListener("click", (event) => {
                event.preventDefault();
                const name = button.dataset.tool;
                const row = [...document.querySelectorAll("a[data-tool]")]
                    .find((link) => link.dataset.tool === name);
                toggleTool(name, row || undefined);
            });
        });
    });

    /**
     * The viewer leaving the screen, and coming back, are onHide() and onShow().
     *
     * appRouter.js can put a whole page over the live viewer without unloading
     * anything, so a tool's panel can stop being on screen without any tool
     * having been switched. To a controller that is exactly what folding its
     * card is -- its panel is not visible, and anything it hung on the document
     * or the viewer canvas must stand down -- so it is reported through the hook
     * that already means that, rather than as a second lifecycle every plugin
     * would have to learn.
     *
     * Only the tool that is ON SCREEN, which is the same set fold() and show()
     * act on: a folded card was already stood down, and standing it down twice
     * would be matched by waking it when the user comes back to a card they
     * left closed.
     */
    function forEachShownTool(action) {
        for (const name of loadedTools.keys()) {
            if (!isOpen(name)) continue;
            try {
                action(loadedTools.get(name)?.sidebarController);
            } catch (error) {
                console.error(`toolLoader: ${name} failed on a viewer change`, error);
            }
        }
    }

    window.addEventListener("plexora:viewer-hidden",
        () => forEachShownTool((controller) => controller?.onHide?.()));
    window.addEventListener("plexora:viewer-shown",
        () => forEachShownTool((controller) => controller?.onShow?.()));

    return {
        hideToolPanel: hideTool,
        registerLoaded,
        /** A plugin's assets, loaded once each, scripts run in the order
         *  given: the Samples page's tabs load a plugin's files with these
         *  (samplesTabs.js) exactly as opening its tool does. */
        loadScripts,
        loadStyle,
        /** Which tool's panels are showing, for a tool deciding whether its own
         *  global shortcuts should be listening. */
        activeTool: () => activeToolName,
        /** Whether a tool's layer is currently drawn, for a controller that has
         *  to answer the same question its card's eye does. */
        isToolVisible: (name) => Boolean(loadedTools.get(name)?.visible),
        setToolVisible,
        setToolCollapsed,
        /** Fold every tool card. Core's Layers panel calls this when one of its
         *  own cards opens -- see layerManager's openOnly. */
        collapseAllCards,
        removeTool,
        /** Whether this tool is on screen -- selected and expanded, or sharing
         *  the screen as half of a coexisting pair. */
        isToolOpen: isOpen,
        /** Open the tool, or close it if it is already open. What the Tools-menu
         *  row does, and what its shortcut therefore does. */
        toggleTool,
        /** Open a tool (or bring a loaded one back) and resolve with the
         *  outcome once its controller is live. The agent bridge's
         *  `open_tool`; the Tools menu goes through toggleTool. */
        openTool,
        /** Close a tool the way its own close does -- folded, not unloaded,
         *  for a carded tool; the plugin's own close for a card-less one. */
        closeTool,
        /** Open `toolName` WITHOUT standing `anchorToolName` down -- the one
         *  sanctioned exception to single-active. Both cards stay expanded and
         *  both layers stay drawn until a third tool opens or either half is
         *  closed. Cell Explorer's Overlay ROI row is the caller. */
        openToolAlongside,
        /** Whether this tool is sharing the screen with another right now. */
        isCoexisting,
        /** The tool it is sharing with, or null. */
        coexistPartner: (name) => (isCoexisting(name) ? pairPartner(name) : null),
        /** Every loaded tool, top card first. */
        loadedTools: () => Array.from(loadedTools.keys()),
        /** Which tools are open and how they are arranged, for a walk to a
         *  sibling sample. See services/carryOver.js. */
        snapshot,
        /** Put that arrangement back on the sample just opened. */
        restore,
    };
})();
