/**
 * guide.js -- `window.PlexoraGuide`, the guided-analysis facade.
 *
 * Core knows nothing about notebooks. A page that can show a guide registers
 * a HOST (where the card goes and how a step's target is found on it); a
 * plugin that owns guides registers a PROVIDER (the guide, the server's state
 * of it, and where progress is stored). This file joins the two with the
 * engine (services/guideEngine.js), the geometry (services/guidePlacement.js)
 * and the drawing (views/guideOverlay.js), and is inert until a guide starts:
 * no listener, no request, no element.
 *
 *   PlexoraGuide.host(id, {active, mount, root, resolve, reveal, obstacles,
 *                          insets, travel, pillMount, z})       -> unhost()
 *   PlexoraGuide.provider(name, {catalog, load, save, state, decline})
 *                                                               -> unregister()
 *   PlexoraGuide.anchors(host, {name: selector | fn(target, ctx)}) -> unregister()
 *   PlexoraGuide.route(host, fn(step) -> {text, label, go})     -> unregister()
 *   PlexoraGuide.start(provider, ref, guideId, {at, cell})       -> Promise<bool>
 *   PlexoraGuide.offer(provider, ref, guideId)                   -> Promise<bool>
 *   PlexoraGuide.resume([provider, ref, guideId])                -> Promise<bool>
 *   PlexoraGuide.push(provider, ref, state)     a new server state
 *   PlexoraGuide.signal(name, detail)           `complete.on: "signal:<name>"`
 *   next / prev / goto(stepId) / skip / choose(stage, option) / hide / show /
 *   exit / restart / owns(node) / flush() / session() / snapshot() /
 *   on(event, fn) ("change", "step", "hide", "show", "exit", "browse") /
 *   prefs.get() / prefs.set({auto})
 *
 * TARGETS ARE DESCRIPTORS, never elements: re-resolved on every layout tick,
 * because hosts replace their nodes freely. A tick is a capture-phase scroll,
 * a resize, a ResizeObserver on the target and the mount, or a
 * MutationObserver on the host's root -- coalesced to one frame, then a
 * settle loop until the target has been still for six frames. There is no
 * permanent frame loop.
 *
 * COMPLETION never depends on catching an event: the server judges every
 * predicate, and an event (a click on the target, a signal) only completes a
 * step that has no predicate, or asks the provider for a fresh state.
 *
 * THE SESSION survives a page change in sessionStorage
 * (`plexora:guide-session` = {provider, ref, guide, step, hidden, at}, `at`
 * the time it was written); a provider script calls `resume()` on load.
 * Plugin scripts run before this deferred one, so a script that needs the
 * facade at load pushes a function onto `window.PlexoraGuideReady` (an array
 * until this file runs) or listens for `plexora:guide-ready`.
 *
 * WORDS. The card's own words (its kicker, the pill, the menu, the offer's
 * "Don't show" button) come from `guide.labels` when a provider sends them, so
 * an app tutorial does not talk about notebooks; without them the card reads
 * as the notebook's guided analysis always has.
 *
 * ANCHORS AND ROUTES. A page's host need not know every control a guide on it
 * can point at: `anchors(host, map)` adds names any plugin may contribute
 * (looked up after the host's own resolver, before `{guide}`/`{selector}`),
 * and `route(host, fn)` says how to get to a host from elsewhere when the page
 * the user is on has no travel of its own for it.
 *
 * Classic script: `window.PlexoraGuide` (and globalThis, for node).
 */
(function (global) {
    "use strict";

    const SESSION_KEY = "plexora:guide-session";
    const SAVE_DELAY_MS = 250;
    const SETTLE_FRAMES = 6;
    //: How often a deferred auto-advance asks again.
    const RETRY_MS = 300;
    //: An event on a step with a predicate asks the server again this soon.
    const REFETCH_MS = 300;
    //: The zone a target's popover opens into, kept clear of the card.
    const KEEP_OUT = { width: 360, height: 520 };
    //: Space kept between the safe area and the window's (or the host's) edge.
    const EDGE = 8;
    const POPUPS = '[role="menu"],[role="listbox"],[role="dialog"],[role="alertdialog"]';
    const MENUS = ".plx-menu, .dropdown-menu.show";
    const TOASTS = ".plx-toast-host";
    //: How long an action step waits before a pointer taps its control (compact cards).
    const NUDGE_MS = 4500;
    const BINDING_NOTE = "The cell this step was on is gone, so the guide moved to the first step not done.";

    const clock = { now: () => Date.now() };
    const hosts = new Map();
    const providers = new Map();
    const anchorMaps = new Map();   // host -> [{name: selector | fn}]
    const routes = new Map();       // host -> fn(step) -> {text, label, go}
    const listeners = new Map();

    let S = null;                 // the session on screen
    let overlay = null;
    let pendingOps = [];
    let opsFor = null;            // {provider, ref} the queued ops belong to
    let saveTimer = null;
    let tickTimer = null;
    let refetchTimer = null;
    let frame = null;
    let settle = 0;
    let lastRect = null;
    let tracking = false;
    let wired = false;
    let lastPlace = null;
    let lastPlaceFor = null;
    let naturalSize = null;
    let portaled = false;
    let resizeObserver = null;
    let mutationObserver = null;
    const observed = { target: null, mount: null, root: null };
    let wantResume = null;
    let loading = null;
    let prefsCache = null;
    let surfaced = null;

    const win = () => global;
    const doc = () => global.document;

    // -- small things -------------------------------------------------------------

    function call(fn, ...args) {
        if (typeof fn !== "function") return undefined;
        try {
            return fn(...args);
        } catch (error) {
            console.error("guide: a host or provider call failed", error);
            return undefined;
        }
    }

    function sameRef(a, b) {
        if (a === b) return true;
        try {
            return JSON.stringify(a) === JSON.stringify(b);
        } catch (error) {
            return false;
        }
    }

    function store() {
        try {
            return global.sessionStorage || null;
        } catch (error) {
            return null;
        }
    }

    function url(path) {
        return typeof global.plexoraUrl === "function" ? global.plexoraUrl(path) : `/${path}`;
    }

    function emit(name, detail) {
        for (const fn of listeners.get(name) || []) {
            try {
                fn(detail);
            } catch (error) {
                console.error(`guide: a "${name}" listener failed`, error);
            }
        }
    }

    /** The card's word for `key`: the guide's own (`guide.labels`), else the
     *  guided analysis's. */
    function word(key, fallback) {
        const labels = S && S.guide && S.guide.labels;
        const value = labels && labels[key];
        return typeof value === "string" && value ? value : fallback;
    }

    /** Short cards (the app's tutorials): one line of text, no block headings, a pointer on the control
     *  when nothing happens, and Skip that may do the step's fallback. The notebook's guide is not. */
    function compact() {
        return Boolean(S && S.guide && S.guide.labels && S.guide.labels.compact);
    }

    function acts(step) {
        return Boolean(step && step.complete && (step.complete.has_when || step.complete.on));
    }

    function reducedMotion() {
        try {
            const root = doc() && doc().documentElement;
            if (root && root.classList && root.classList.contains("plx-reduced-motion")) return true;
            return Boolean(global.matchMedia && global.matchMedia("(prefers-reduced-motion: reduce)").matches);
        } catch (error) {
            return false;
        }
    }

    function raf(fn) {
        return typeof global.requestAnimationFrame === "function"
            ? global.requestAnimationFrame(fn) : global.setTimeout(fn, 16);
    }

    function viewport() {
        const d = doc();
        const width = global.innerWidth || (d && d.documentElement && d.documentElement.clientWidth) || 1024;
        const height = global.innerHeight || (d && d.documentElement && d.documentElement.clientHeight) || 768;
        return { left: 0, top: 0, width, height };
    }

    function computed(node) {
        try {
            return global.getComputedStyle ? global.getComputedStyle(node) : null;
        } catch (error) {
            return null;
        }
    }

    function boxOf(node) {
        if (!node || typeof node.getBoundingClientRect !== "function") return null;
        const r = node.getBoundingClientRect();
        if (!r) return null;
        const width = r.width !== undefined ? r.width : (r.right - r.left);
        const height = r.height !== undefined ? r.height : (r.bottom - r.top);
        return { left: r.left, top: r.top, width, height };
    }

    function shown(node) {
        if (!node || node.hidden) return false;
        const style = computed(node);
        if (style && (style.display === "none" || style.visibility === "hidden")) return false;
        const box = boxOf(node);
        return Boolean(box && box.width > 0 && box.height > 0);
    }

    /** The part of `node` that can be seen: its box cut by every ancestor
     *  that clips (overflow other than visible) and by the window. */
    function visibleRect(node) {
        if (!node || node.isConnected === false || node.hidden) return null;
        const box = boxOf(node);
        if (!box || box.width <= 0 || box.height <= 0) return null;
        let left = box.left;
        let top = box.top;
        let right = box.left + box.width;
        let bottom = box.top + box.height;
        const d = doc();
        for (let at = node.parentNode; at && at.nodeType === 1 && at !== d.body && at !== d.documentElement;
            at = at.parentNode) {
            const style = computed(at);
            if (!style) continue;
            if (style.display === "none") return null;
            const flow = `${style.overflow || ""} ${style.overflowX || ""} ${style.overflowY || ""}`;
            if (/auto|scroll|hidden|clip/.test(flow)) {
                const clip = boxOf(at);
                if (clip) {
                    left = Math.max(left, clip.left);
                    top = Math.max(top, clip.top);
                    right = Math.min(right, clip.left + clip.width);
                    bottom = Math.min(bottom, clip.top + clip.height);
                }
            }
            if (style.position === "fixed") break;
        }
        const view = viewport();
        left = Math.max(left, 0);
        top = Math.max(top, 0);
        right = Math.min(right, view.width);
        bottom = Math.min(bottom, view.height);
        if (right - left < 2 || bottom - top < 2) return null;
        return { left, top, width: right - left, height: bottom - top };
    }

    function escapeValue(value) {
        if (global.CSS && typeof global.CSS.escape === "function") return global.CSS.escape(String(value));
        return String(value).replace(/["\\]/g, "\\$&");
    }

    // -- hosts --------------------------------------------------------------------

    function isActive(adapter) {
        return Boolean(adapter) && Boolean(call(adapter.active));
    }

    function activeHost(id) {
        const adapter = id ? hosts.get(id) : null;
        return isActive(adapter) ? adapter : null;
    }

    function anyActiveHost() {
        for (const [id, adapter] of hosts) if (isActive(adapter)) return { id, adapter };
        return null;
    }

    function context(step) {
        const bindings = S && S.engine ? S.engine.bindings() : {};
        return {
            step,
            stepId: step ? step.id : null,
            guide: S ? S.guideId : null,
            cell: step ? bindings[step.id] || null : null,
            bindings,
            state: S ? S.state : null,
            /** "@<stepId>" -> the cell that step is bound to. */
            cellOf: (ref) => (typeof ref === "string" && ref.startsWith("@") ? bindings[ref.slice(1)] || null : ref),
        };
    }

    function defaultResolve(target) {
        const d = doc();
        if (!target || !d) return null;
        try {
            if (target.selector) {
                const found = d.querySelector(target.selector);
                if (found) return found;
            }
            if (target.guide) return d.querySelector(`[data-guide="${escapeValue(target.guide)}"]`);
        } catch (error) {
            return null;
        }
        return null;
    }

    function anchorResolve(step) {
        const name = step.target && step.target.anchor;
        if (!name) return null;
        for (const map of [...(anchorMaps.get(step.host) || []), ...(anchorMaps.get("*") || [])]) {
            const how = map[name];
            if (!how) continue;
            let node = null;
            try {
                node = typeof how === "function" ? how(step.target, context(step)) : doc().querySelector(how);
            } catch (error) {
                node = null;
            }
            if (node) return node;
        }
        return null;
    }

    function resolveTarget(step, adapter) {
        if (!step || !step.target) return null;
        let found = null;
        if (adapter && typeof adapter.resolve === "function") {
            found = call(adapter.resolve, step.target, context(step)) || null;
        }
        return found || anchorResolve(step) || defaultResolve(step.target);
    }

    // -- obstacles ----------------------------------------------------------------

    function ownsNode(node) {
        return Boolean(overlay && overlay.owns(node));
    }

    function popupNodes(includeToasts) {
        const d = doc();
        const out = [];
        if (!d || typeof d.querySelectorAll !== "function") return out;
        for (const node of d.querySelectorAll(POPUPS)) {
            if (ownsNode(node) || !shown(node)) continue;
            const style = computed(node);
            if (style && style.position !== "fixed" && style.position !== "absolute") continue;
            out.push(node);
        }
        for (const node of d.querySelectorAll(MENUS)) if (!ownsNode(node) && shown(node)) out.push(node);
        if (includeToasts) {
            for (const node of d.querySelectorAll(TOASTS)) if (!ownsNode(node) && shown(node)) out.push(node);
        }
        return out;
    }

    function obstacleRects(adapter, target) {
        const nodes = [...(call(adapter && adapter.obstacles, target) || []), ...popupNodes(true)];
        const seen = new Set();
        const out = [];
        for (const node of nodes) {
            if (!node || seen.has(node)) continue;
            seen.add(node);
            // A panel the target sits in is the target's surroundings, not
            // something to keep clear of.
            if (target && node.contains && node.contains(target)) continue;
            if (!shown(node)) continue;
            const box = boxOf(node);
            if (box) out.push(box);
        }
        return out;
    }

    /** Auto-advance waits while the pointer is in the card, its menu is
     *  open, or some menu or picker is open on the page. */
    function busy() {
        if (overlay && (overlay.pointerInside() || overlay.menuOpen())) return true;
        return popupNodes(false).length > 0;
    }

    function keepOutFor(rect, node, step) {
        if (!rect) return null;
        const target = (step && step.target) || {};
        let opens = target.opens === "above" || target.opens === "below" ? target.opens : null;
        if (!opens && node && node.getAttribute) {
            const popup = node.getAttribute("aria-haspopup");
            if (popup && popup !== "false") opens = "below";
        }
        if (!opens) return null;
        const view = viewport();
        const below = view.height - (rect.top + rect.height);
        const above = rect.top;
        if (opens === "below" && below < KEEP_OUT.height && above > below) opens = "above";
        else if (opens === "above" && above < KEEP_OUT.height && below > above) opens = "below";
        if (opens === "below") {
            const top = rect.top + rect.height;
            return { left: rect.left, top, width: KEEP_OUT.width, height: Math.max(0, Math.min(KEEP_OUT.height, view.height - top)) };
        }
        const top = Math.max(0, rect.top - KEEP_OUT.height);
        return { left: rect.left, top, width: KEEP_OUT.width, height: rect.top - top };
    }

    function modalOnTop() {
        const d = doc();
        try {
            return d.querySelector("dialog[open]:modal");
        } catch (error) {
            return null;
        }
    }

    // -- the overlay --------------------------------------------------------------

    /** The state to start again from: the provider's, without the ticks of the run just thrown away.
     *  The saved restart reaches the provider later; a state that still carries its marks would tick
     *  a step the user has not done in this run (a provider with no `reset` keeps the last state). */
    function stateAfterRestart(guideId) {
        const impl = S && providers.get(S.provider);
        const fresh = impl && typeof impl.reset === "function" ? call(() => impl.reset(S.ref, guideId)) : null;
        if (fresh) S.state = fresh;
        return S.state || {};
    }

    function ensureOverlay() {
        if (overlay) return overlay;
        overlay = global.PlexoraGuideOverlay.create({ onAction, window: global, document: doc() });
        return overlay;
    }

    function mountIn(adapter) {
        if (portaled) return;
        const mount = call(adapter && adapter.mount) || doc().body;
        overlay.mount(mount);
        overlay.setZ(adapter ? adapter.z : null);
    }

    function unportal() {
        if (!portaled) return;
        portaled = false;
        if (typeof PopoverPortal !== "undefined") PopoverPortal.detach(overlay.layer);
        else overlay.layer.remove();
    }

    // -- the card's words ---------------------------------------------------------

    function stageEntry(stageId) {
        return S.engine.outline().find((s) => s.id === stageId) || null;
    }

    function positionOf(step) {
        const entry = stageEntry(step.stage);
        const ids = entry ? entry.stepIds : [step.id];
        const at = Math.max(0, ids.indexOf(step.id));
        return { entry, ids, at, n: ids.length };
    }

    function pillText() {
        const step = S && S.engine ? S.engine.current() : null;
        if (!step) return word("pill", "Guide");
        if (compact()) {
            const path = S.engine.path();
            return `${word("pill", "Guide")} · ${path.indexOf(step.id) + 1} of ${path.length}`;
        }
        const { entry, at, n } = positionOf(step);
        return `${word("pill", "Guide")} \u00B7 ${(entry && entry.title) || ""} ${at + 1}/${n}`.replace(/\s+/g, " ");
    }

    function menuItems() {
        const items = [];
        if ((listeners.get("browse") || []).length) items.push({ id: "browse", label: word("browse", "Browse guides") });
        items.push({ id: "restart", label: word("restart", "Restart guide") });
        items.push({ id: "auto", label: "Show automatically", checked: !prefsCache || prefsCache.auto !== false });
        if (overlay && overlay.pin()) items.push({ id: "unpin", label: "Reset position" });
        items.push({ id: "exit", label: word("exit", "Exit guide") });
        return items;
    }

    function stepModel() {
        const engine = S.engine;
        const step = engine.current();
        if (!step) return null;
        const { entry, ids, at, n } = positionOf(step);
        const fill = engine.fill;
        const text = step.text || {};
        const st = (engine.state() && engine.state().steps && engine.state().steps[step.id]) || {};
        const done = engine.isDone(step.id);
        const notices = [];
        if (S.note) notices.push({ kind: "info", text: S.note });
        if (entry && !entry.available) {
            const link = entry.link_stage ? engine.stage(entry.link_stage) : null;
            notices.push({
                kind: "blocked",
                text: entry.reason || "This stage cannot run yet.",
                action: link ? { label: `Go to ${link.title || "that stage"}`, action: "goto-stage", arg: link.id } : null,
            });
        }
        if (entry && entry.outdated) {
            notices.push({ kind: "outdated",
                           text: fill(text.outdated) || entry.outdated_reason || "A result this stage reads has changed." });
        }
        if (done && text.done) notices.push({ kind: "done", text: fill(text.done) });
        if (step.writes && !done) {
            notices.push({ kind: "info", text: word("writes", "This step saves something to your project.") });
        }
        if (st.failed) notices.push({ kind: "failed", text: "The last run of this step failed." });
        const path = engine.path();
        const index = path.indexOf(step.id);
        const last = index === path.length - 1;
        const hasWhen = Boolean(step.complete && step.complete.has_when);
        const firstOfOption = entry && entry.choose && step.option
            && (engine.stage(step.stage).choose.options.find((o) => o.id === step.option) || { steps: [] })
                .steps.map((s) => s.id)[0] === step.id;
        if (compact()) {
            return {
                id: step.id,
                region: word("kicker", "Guided analysis"),
                // The whole tutorial as segments and a counter; the stage's name is left to the
                // control, which says where the user is.
                stage: "",
                count: `${index + 1} of ${path.length}`,
                dots: path.map((id) => (id === step.id ? "current" : engine.statusOf(id))),
                title: fill(step.title),
                status: engine.statusOf(step.id),
                offscreen: false,
                notices: notices.filter((x) => x.kind !== "done"),
                blocks: [{ label: "", text: fill(text.how) }],
                more: "",
                docs: [],
                choose: null,
                prev: index > 0,
                next: last ? "Finish" : (done || !acts(step) ? "Next" : "Skip"),
                showMe: false,
                compact: true,
                menu: menuItems(),
            };
        }
        return {
            id: step.id,
            region: word("kicker", "Guided analysis"),
            stage: (entry && entry.title) || "",
            count: `${at + 1} of ${n}`,
            dots: ids.map((id) => (id === step.id ? "current" : engine.statusOf(id))),
            title: fill(step.title),
            status: engine.statusOf(step.id),
            offscreen: false,
            notices,
            blocks: [
                { label: "Why", text: fill(text.why) },
                { label: "Do this", text: fill(text.how) },
                { label: "What to look for", text: fill(text.look) },
                { label: "Next", text: fill(text.next) },
            ],
            more: fill(text.more),
            docs: step.docs || [],
            choose: entry && entry.choose && (at === 0 || firstOfOption)
                ? { ...entry.choose, stage: entry.id } : null,
            prev: index > 0,
            next: last ? "Finish" : (done || !hasWhen ? "Next" : "Skip"),
            showMe: Boolean(step.target),
            menu: menuItems(),
        };
    }

    // -- layout -------------------------------------------------------------------

    function layoutSoon(reason) {
        if (!S) return;
        if (reason === "scroll") tracking = true;
        settle = 0;
        if (frame !== null) return;
        frame = raf(onFrame);
    }

    function onFrame() {
        frame = null;
        const before = lastRect;
        layoutNow();
        const same = sameRect(before, lastRect);
        settle = same ? settle + 1 : 0;
        if (settle < SETTLE_FRAMES && S) {
            frame = raf(onFrame);
        } else if (tracking) {
            tracking = false;
            layoutNow();
        }
    }

    function sameRect(a, b) {
        if (!a || !b) return a === b;
        return Math.abs(a.left - b.left) < 0.5 && Math.abs(a.top - b.top) < 0.5
            && Math.abs(a.width - b.width) < 0.5 && Math.abs(a.height - b.height) < 0.5;
    }

    function observe(target, adapter) {
        const mount = call(adapter && adapter.mount) || null;
        if (typeof global.ResizeObserver === "function") {
            if (!resizeObserver) resizeObserver = new global.ResizeObserver(() => layoutSoon("resize"));
            for (const [key, node] of [["target", target], ["mount", mount]]) {
                if (observed[key] === node) continue;
                if (observed[key]) resizeObserver.unobserve(observed[key]);
                if (node) resizeObserver.observe(node);
                observed[key] = node;
            }
        }
        const root = call(adapter && adapter.root) || null;
        if (typeof global.MutationObserver === "function" && observed.root !== root) {
            if (mutationObserver) mutationObserver.disconnect();
            mutationObserver = null;
            observed.root = root;
            if (root) {
                mutationObserver = new global.MutationObserver((records) => {
                    // The card and the ring live inside the host's root: their
                    // own changes are not news.
                    if (records.every((r) => ownsNode(r.target))) return;
                    layoutSoon("mutation");
                });
                mutationObserver.observe(root, {
                    childList: true, subtree: true, attributes: true,
                    attributeFilter: ["class", "hidden", "open", "aria-expanded", "data-guide-state"],
                });
            }
        }
    }

    function unobserve() {
        if (resizeObserver) resizeObserver.disconnect();
        if (mutationObserver) mutationObserver.disconnect();
        resizeObserver = null;
        mutationObserver = null;
        observed.target = observed.mount = observed.root = null;
    }

    function place(rect, node, step, adapter) {
        const view = viewport();
        const insets = call(adapter && adapter.insets, node) || {};
        const l = (Number(insets.left) || 0) + EDGE;
        const t = (Number(insets.top) || 0) + EDGE;
        const safe = {
            left: l, top: t,
            width: Math.max(0, view.width - l - (Number(insets.right) || 0) - EDGE),
            height: Math.max(0, view.height - t - (Number(insets.bottom) || 0) - EDGE),
        };
        const measured = overlay.cardSize();
        if (!overlay.card.classList.contains("is-compact")) naturalSize = measured;
        const size = { ...(naturalSize || measured) };
        size.compactHeight = Math.min(size.height, 168);
        const pos = global.PlexoraGuidePlacement.place({
            view, safe, target: rect,
            keepOut: keepOutFor(rect, node, step),
            obstacles: obstacleRects(adapter, node),
            size,
            prefer: (step && step.prefer) || null,
            // A short card starts each step beside its own control, not where the last one was.
            previous: compact() && step && lastPlaceFor !== step.id ? null : lastPlace,
            pinned: overlay.pin(),
        });
        overlay.placeCard(pos);
        lastPlace = pos;
        lastPlaceFor = step ? step.id : null;
        return pos;
    }

    function layoutNow() {
        if (!S || !S.engine) return;
        const ov = ensureOverlay();
        // The app's tutorials draw in their own colours (main.css), apart from the interface's.
        ov.layer.classList.toggle("is-tutorial", compact());
        // There, × ends the tutorial and the minimise button pauses it; the notebook's × hides.
        ov.setExits(compact());
        const step = S.engine.current();

        if (S.intro) {
            const here = activeHost(step && step.host) || (anyActiveHost() || {}).adapter;
            if (!here) { ov.hideAll(); return; }
            mountIn(here);
            if (S.dirty || ov.mode() !== "intro") {
                ov.renderIntro(S.intro);
                S.dirty = false;
            }
            ov.ringTo(null);
            lastRect = null;
            place(null, null, null, here);
            return;
        }

        if (S.hidden || !step) {
            ov.hideCard();
            lastRect = null;
            const here = activeHost(step && step.host) || (anyActiveHost() || {}).adapter;
            if (!here || !step) { ov.hidePill(); return; }
            mountIn(here);
            ov.showPill(call(here.pillMount) || null, pillText());
            return;
        }
        ov.hidePill();

        const adapter = activeHost(step.host);
        if (!adapter) {
            const other = anyActiveHost();
            if (!other) { ov.hideAll(); lastRect = null; return; }
            // A dialog the travel button opened (a picker of where to go) owns the
            // screen: the card waits behind nothing, it stands down.
            if (modalOnTop()) { ov.standDown(true); lastRect = null; return; }
            ov.standDown(false);
            unportal();
            mountIn(other.adapter);
            const travel = call(other.adapter.travel, step.host, step) || call(routes.get(step.host), step) || null;
            S.travel = travel;
            const { entry, at, n } = positionOf(step);
            const path = S.engine.path();
            const index = path.indexOf(step.id);
            if (S.dirty || ov.mode() !== "travel") {
                ov.renderTravel({
                    region: word("kicker", "Guided analysis"),
                    // A tutorial's card shows the whole tutorial's progress, as its steps do.
                    stage: compact() ? "" : (entry && entry.title) || "",
                    count: compact() ? `${index + 1} of ${path.length}` : `${at + 1} of ${n}`,
                    dots: compact() ? path.map((id) => (id === step.id ? "current" : S.engine.statusOf(id))) : [],
                    compact: compact(),
                    title: S.engine.fill(step.title),
                    text: (travel && travel.text) || "This step is on another page.",
                    label: (travel && travel.label) || "",
                    canPrev: at > 0,
                    menu: menuItems(),
                });
                S.dirty = false;
            }
            ov.ringTo(null);
            lastRect = null;
            place(null, null, step, other.adapter);
            return;
        }
        S.travel = null;
        if (surfaced !== step.host) {
            surfaced = step.host;
            handle(S.engine.event("surface", { host: step.host }, clock.now()), false);
            if (!S || !S.engine || S.engine.currentId() !== step.id) {
                if (S) layoutSoon("surface");
                return;
            }
        }

        const node = resolveTarget(step, adapter);
        observe(node, adapter);

        const modal = modalOnTop();
        if (modal && !(node && modal.contains(node))) {
            // A native modal dialog owns the screen: stand down until it closes.
            ov.standDown(true);
            lastRect = null;
            return;
        }
        ov.standDown(false);
        if (modal) {
            if (!portaled) {
                if (typeof PopoverPortal !== "undefined") PopoverPortal.attach(ov.layer);
                else modal.appendChild(ov.layer);
                portaled = true;
            } else if (typeof PopoverPortal !== "undefined") {
                PopoverPortal.reseat(ov.layer);
            }
        } else {
            unportal();
            mountIn(adapter);
        }

        if (S.dirty || ov.mode() !== "step") {
            ov.renderStep(stepModel());
            S.dirty = false;
        }
        if (S.revealPending) {
            S.revealPending = false;
            reveal(step, adapter);
        }

        const rect = node ? visibleRect(node) : null;
        ov.setOffscreen(Boolean(step.target) && !rect);
        // The spotlight leaves clear what the host asks: the tissue image, menus and popovers open now.
        if (typeof ov.setKeep === "function") ov.setKeep(call(adapter.keep, node) || []);
        ov.ringTo(rect, { arrive: Boolean(S.arrive && rect), track: tracking });
        if (rect) S.arrive = false;
        nudge(step, rect);
        lastRect = rect;
        place(rect, node, step, adapter);
    }

    /** A pointer that taps the control of an action step nobody has acted on yet. */
    function nudge(step, rect) {
        const ov = overlay;
        if (!ov || typeof ov.pointAt !== "function") return;
        if (!compact() || !rect || !acts(step) || S.engine.isDone(step.id)) {
            ov.pointAt(null);
            return;
        }
        // A control used by dragging (a two-handle range) is shown being dragged, at once: a tap
        // would teach the wrong movement.
        const gesture = step.target && step.target.gesture;
        if (gesture && typeof ov.dragAt === "function") {
            const adapter = activeHost(step.host);
            const paths = call(adapter && adapter.gesture, gesture, resolveTarget(step, adapter), rect);
            if (paths && paths.length) {
                ov.dragAt(paths);
                return;
            }
        }
        if (S.nudgeStep !== step.id) {
            S.nudgeStep = step.id;
            S.nudgeAt = clock.now() + NUDGE_MS;
            const id = step.id;
            global.setTimeout(() => {
                if (S && S.engine && S.engine.currentId() === id) layoutSoon("nudge");
            }, NUDGE_MS + 30);
        }
        ov.pointAt(clock.now() >= S.nudgeAt ? rect : null, step.target && step.target.point);
    }

    /** Bring the step's target into view: the host's own way (unfold a
     *  cell, open a sidebar), then scroll it in if it is still not seen. */
    function reveal(step, adapter) {
        if (!step || !step.target) return;
        const done = adapter && typeof adapter.reveal === "function"
            ? call(adapter.reveal, step.target, context(step)) : undefined;
        Promise.resolve(done).catch(() => {}).then(() => {
            if (!S || !S.engine || S.engine.currentId() !== step.id) return;
            const node = resolveTarget(step, adapter);
            if (node && !visibleRect(node) && typeof node.scrollIntoView === "function") {
                node.scrollIntoView({ block: "center", inline: "nearest",
                                      behavior: reducedMotion() ? "auto" : "smooth" });
            }
            layoutSoon("reveal");
        });
    }

    // -- effects ------------------------------------------------------------------

    function announceStep() {
        const step = S.engine.current();
        if (!step || !overlay) return;
        const { entry, at, n } = positionOf(step);
        overlay.announce(`Step ${at + 1} of ${n}, ${(entry && entry.title) || ""}: ${S.engine.fill(step.title)}`);
    }

    function handle(fx, layout = true) {
        if (!S) return;
        let moved = null;
        let completed = null;
        let finished = false;
        for (const effect of fx || []) {
            if (effect.type === "save") queueOps(effect.ops);
            else if (effect.type === "advance") {
                moved = effect;
                S.note = effect.why === "binding" ? word("binding", BINDING_NOTE) : null;
                emit("step", { from: effect.from, to: effect.to, why: effect.why });
            } else if (effect.type === "complete") {
                if (effect.by !== "state" && effect.step === S.engine.currentId()) completed = effect.step;
            } else if (effect.type === "outdated") {
                const titles = effect.stages.map((id) => (S.engine.stage(id) || {}).title).filter(Boolean);
                if (titles.length && overlay) overlay.announce(`Out of date: ${titles.join(", ")}`);
            } else if (effect.type === "finished") {
                finished = true;
            }
        }
        if (finished) {
            finish();
            return;
        }
        if (moved) {
            S.arrive = true;
            S.revealPending = true;
            announceStep();
        } else if (completed && overlay) {
            const step = S.engine.step(completed);
            overlay.announce(`Done: ${S.engine.fill(step && step.title)}`);
        }
        S.dirty = true;
        armTick();
        writeNote();
        emit("change", session());
        if (layout) layoutSoon("change");
    }

    function armTick() {
        if (tickTimer !== null) global.clearTimeout(tickTimer);
        tickTimer = null;
        if (!S || !S.engine) return;
        const at = S.engine.pendingAt();
        if (at === null || at === undefined) return;
        const wait = at - clock.now();
        tickTimer = global.setTimeout(() => {
            tickTimer = null;
            if (!S || !S.engine) return;
            const fx = S.engine.tick(clock.now());
            if (fx.length) handle(fx);
            else armTick();
        }, wait > 0 ? wait : RETRY_MS);
    }

    function refetch() {
        if (!S) return;
        const impl = providers.get(S.provider);
        if (!impl || typeof impl.state !== "function") return;
        const { provider, ref } = S;
        if (refetchTimer !== null) global.clearTimeout(refetchTimer);
        refetchTimer = global.setTimeout(() => {
            refetchTimer = null;
            Promise.resolve(call(impl.state, ref))
                .then((state) => { if (state) push(provider, ref, state); })
                .catch(() => {});
        }, REFETCH_MS);
    }

    // -- saving -------------------------------------------------------------------

    /** Ops queued since the last save, folded: the last word on a step's mark,
     *  on the current step, on a stage's choice, or on hidden wins. */
    function coalesce(ops) {
        const keyOf = (op) => {
            if (op.op === "mark" || op.op === "unmark") return `m:${op.step}`;
            if (op.op === "set_current") return "current";
            if (op.op === "choose") return `c:${op.stage}`;
            if (op.op === "bind") return `b:${op.step}`;
            if (op.op === "hide") return "hide";
            return null;
        };
        const last = new Map();
        ops.forEach((op, i) => { const key = keyOf(op); if (key) last.set(key, i); });
        return ops.filter((op, i) => { const key = keyOf(op); return !key || last.get(key) === i; });
    }

    function queueOps(ops) {
        if (!S || !ops || !ops.length) return;
        if (opsFor && (opsFor.provider !== S.provider || !sameRef(opsFor.ref, S.ref))) flushSaves();
        opsFor = { provider: S.provider, ref: S.ref };
        pendingOps.push(...ops);
        if (saveTimer !== null) global.clearTimeout(saveTimer);
        saveTimer = global.setTimeout(() => { saveTimer = null; flushSaves(); }, SAVE_DELAY_MS);
    }

    function flushSaves() {
        if (saveTimer !== null) global.clearTimeout(saveTimer);
        saveTimer = null;
        if (!pendingOps.length || !opsFor) return Promise.resolve(null);
        const ops = coalesce(pendingOps.splice(0));
        const { provider, ref } = opsFor;
        const impl = providers.get(provider);
        if (!impl || typeof impl.save !== "function") return Promise.resolve(null);
        return Promise.resolve(call(impl.save, ref, ops)).then((answer) => {
            if (answer && answer.progress && S && S.provider === provider && sameRef(S.ref, ref)) {
                S.progress = answer.progress;
            }
            return answer || null;
        }).catch((error) => {
            console.error("guide: progress could not be saved", error);
            return null;
        });
    }

    // -- the session note ---------------------------------------------------------

    function writeNote() {
        const s = store();
        if (!s || !S || S.intro) return;
        try {
            s.setItem(SESSION_KEY, JSON.stringify({
                provider: S.provider, ref: S.ref, guide: S.guideId,
                step: S.engine ? S.engine.currentId() : null, hidden: Boolean(S.hidden), at: clock.now(),
            }));
        } catch (error) {
            // Storage refused: the server's progress still has the step.
        }
    }

    function readNote() {
        const s = store();
        if (!s) return null;
        try {
            const note = JSON.parse(s.getItem(SESSION_KEY) || "null");
            return note && note.provider && note.guide ? note : null;
        } catch (error) {
            return null;
        }
    }

    function clearNote() {
        const s = store();
        try {
            if (s) s.removeItem(SESSION_KEY);
        } catch (error) {
            // Nothing to clear.
        }
    }

    // -- document listeners -------------------------------------------------------

    function onDocEvent(kind, event) {
        if (!S || !S.engine || S.intro || ownsNode(event.target)) return;
        const step = S.engine.current();
        if (!step || !step.target) return;
        const adapter = activeHost(step.host);
        if (!adapter && hosts.has(step.host)) return;
        const node = resolveTarget(step, adapter);
        if (!node || !(node === event.target || (node.contains && node.contains(event.target)))) return;
        handle(S.engine.event(kind, { stepId: step.id }, clock.now()));
        if (step.complete && step.complete.has_when) refetch();
    }

    const onClick = (event) => onDocEvent("click", event);
    const onInput = (event) => onDocEvent("input", event);
    const onScroll = () => layoutSoon("scroll");
    const onResize = () => layoutSoon("resize");
    const onPageHide = () => flush();

    function wire() {
        if (wired) return;
        const d = doc();
        if (!d || typeof d.addEventListener !== "function") return;
        wired = true;
        d.addEventListener("click", onClick, true);
        d.addEventListener("input", onInput, true);
        d.addEventListener("change", onInput, true);
        global.addEventListener("scroll", onScroll, true);
        global.addEventListener("resize", onResize);
        global.addEventListener("pagehide", onPageHide);
    }

    function unwire() {
        if (!wired) return;
        wired = false;
        const d = doc();
        d.removeEventListener("click", onClick, true);
        d.removeEventListener("input", onInput, true);
        d.removeEventListener("change", onInput, true);
        global.removeEventListener("scroll", onScroll, true);
        global.removeEventListener("resize", onResize);
        global.removeEventListener("pagehide", onPageHide);
        unobserve();
    }

    function teardown() {
        for (const timer of [tickTimer, refetchTimer]) if (timer !== null) global.clearTimeout(timer);
        tickTimer = refetchTimer = null;
        unwire();
        if (overlay) {
            overlay.hideAll();
            unportal();
        }
        lastPlace = null;
        lastRect = null;
        surfaced = null;
        S = null;
    }

    // -- opening ------------------------------------------------------------------

    function engineOptions(at, resume) {
        return { defer: busy, at: at || null, resume: Boolean(resume) };
    }

    /** Load a guide and put it on screen. `mode`: "start" (the user asked for
     *  it), "resume" (a page load, or a host coming back) or "offer". */
    function open(providerName, ref, guideId, opts = {}) {
        const impl = providers.get(providerName);
        if (!impl || typeof impl.load !== "function") return Promise.resolve(false);
        const token = {};
        loading = token;
        flushSaves();
        return Promise.resolve(impl.load(ref, guideId, { at: opts.at || null, cell: opts.cell || null }))
            .then((loaded) => {
                if (loading !== token) return false;
                loading = null;
                if (!loaded || !loaded.guide) return false;
                teardown();
                const guide = loaded.guide;
                const progress = loaded.progress || {};
                const state = loaded.state || {};
                S = {
                    provider: providerName, ref, guideId: guide.id, guide, progress, state,
                    engine: null, hidden: false, intro: null, dirty: true,
                    arrive: true, revealPending: true, note: null, travel: null,
                };
                S.engine = global.PlexoraGuideEngine.create(guide, progress, engineOptions(opts.at, opts.mode === "resume"));
                ensureOverlay();
                wire();
                if (prefsCache === null) prefs.get().then(() => { if (S) { S.dirty = true; layoutSoon(); } });
                if (opts.mode === "offer") {
                    S.engine.apply(state, clock.now());        // baseline, nothing saved
                    S.intro = introModel();
                    layoutSoon("open");
                    return true;
                }
                if (opts.mode === "start" && !opts.at && !opts.cell) {
                    // Started again after every step was done: from the top,
                    // not on its last step. What the notebook holds is still
                    // recognised (the baseline pass marks it again).
                    const probe = global.PlexoraGuideEngine.create(guide, progress, engineOptions(null));
                    probe.apply(state, clock.now());
                    const p = probe.progressOf();
                    const entry = (progress.guides || {})[guide.id];
                    if (entry && p.total && p.done >= p.total) {
                        queueOps([{ op: "restart", guide: guide.id }]);
                        const fresh = { status: "active", current: null, choices: {}, bindings: {}, steps: {}, stack: [] };
                        S.progress = { ...progress, guides: { ...(progress.guides || {}), [guide.id]: fresh } };
                        S.engine = global.PlexoraGuideEngine.create(guide, S.progress, engineOptions(null));
                        stateAfterRestart(guide.id);
                    }
                }
                if (opts.mode === "start") {
                    const op = { op: "start", guide: guide.id };
                    if (opts.at) op.at = opts.at;
                    if (opts.cell) op.cell = opts.cell;
                    queueOps([op]);
                    if (progress.hidden) queueOps([{ op: "hide", hidden: false }]);
                } else {
                    S.hidden = opts.hidden !== undefined ? Boolean(opts.hidden) : Boolean(progress.hidden);
                }
                handle(S.engine.apply(S.state || state, clock.now()), false);
                announceStep();
                layoutSoon("open");
                return true;
            })
            .catch((error) => {
                if (loading === token) loading = null;
                console.error("guide: could not load the guide", error);
                return false;
            });
    }

    /** The provider's guide changed under the session: a stage appeared once
     *  the data allowed it, or wording follows the data. Load it again and
     *  carry this session's progress over, on the same step. */
    function replan(state) {
        const keep = S;
        const impl = keep && providers.get(keep.provider);
        if (!impl || keep.replanning) return;
        keep.replanning = true;
        Promise.resolve(impl.load(keep.ref, keep.guideId, {}))
            .then((loaded) => {
                if (S !== keep || !loaded || !loaded.guide) return;
                const entry = S.engine.progress();
                const progress = { ...(S.progress || {}), guides: { ...((S.progress || {}).guides || {}), [S.guideId]: entry } };
                S.guide = loaded.guide;
                S.progress = progress;
                S.state = loaded.state || state;
                S.engine = global.PlexoraGuideEngine.create(loaded.guide, progress, engineOptions(null));
                S.dirty = true;
                handle(S.engine.apply(S.state, clock.now()), false);
                layoutSoon("replan");
            })
            .catch((error) => console.error("guide: could not load the guide again", error))
            .then(() => { keep.replanning = false; });
    }

    function introModel() {
        const engine = S.engine;
        const found = engine.outline()
            .filter((stage) => stage.steps.done > 0)
            .map((stage) => (stage.steps.done === stage.steps.total
                ? `${stage.title}: done`
                : `${stage.title}: ${stage.steps.done} of ${stage.steps.total} steps`));
        const step = engine.current();
        const stage = step ? engine.stage(step.stage) : null;
        return {
            kicker: word("kicker", "Guided analysis"),
            title: S.guide.title || word("kicker", "Guided analysis"),
            summary: S.guide.summary || "",
            meta: S.guide.meta || "",
            foundLabel: word("found", ""),
            neverLabel: word("never", ""),
            found,
            startAt: step ? `${(stage && stage.title) || ""} \u00B7 ${engine.fill(step.title)}` : "",
            auto: !prefsCache || prefsCache.auto !== false,
        };
    }

    function finish() {
        const guide = S.guideId;
        const { provider, ref } = S;
        queueOps([{ op: "exit", guide, finished: true }]);
        flushSaves();
        clearNote();
        if (overlay) overlay.announce(`${word("pill", "Guide")} finished`);
        teardown();
        emit("exit", { guide, provider, ref, finished: true });
    }

    // -- the overlay's buttons ----------------------------------------------------

    function onAction(name, detail) {
        if (!S) return;
        switch (name) {
        case "next": nextOrSkip(); break;
        // Skip a part that is somewhere else: every step in a row on that page.
        case "skippart": {
            const away = S.engine.current() && S.engine.current().host;
            for (let i = 0; i < 64; i += 1) {
                const step = S.engine.current();
                if (!step || step.host !== away) break;
                api.next();
                if (S.engine.current() === step) break;
            }
            break;
        }
        case "prev": api.prev(); break;
        case "showme": showMe(); break;
        case "hide": api.hide(); break;
        case "close": api.exit(); break;
        case "pill": {
            // The pill is a guide control: pressed from the keyboard, focus
            // follows it into the card rather than falling to the page.
            const d = doc();
            const fromKeys = Boolean(overlay && d && overlay.pill.contains(d.activeElement));
            api.show();
            if (fromKeys) {
                raf(() => {
                    if (S && overlay && !overlay.card.hidden) overlay.card.focus({ preventScroll: true });
                });
            }
            break;
        }
        case "goto-stage": handle(S.engine.event("goto", { stage: detail }, clock.now())); break;
        case "choose": if (detail) api.choose(detail.stage, detail.option); break;
        case "travel": if (S.travel && typeof S.travel.go === "function") call(S.travel.go); break;
        case "pinned": lastPlace = null; layoutSoon("pin"); break;
        case "menu":
            if (detail === "exit") api.exit();
            else if (detail === "restart") api.restart();
            else if (detail === "auto") prefs.set({ auto: Boolean(prefsCache && prefsCache.auto === false) });
            else if (detail === "unpin") { overlay.unpin(); lastPlace = null; S.dirty = true; layoutSoon("pin"); }
            else if (detail === "browse") emit("browse", api.snapshot());
            break;
        case "intro-start": startFromIntro(); break;
        case "intro-later": declineIntro(false); break;
        case "intro-never": declineIntro(true); break;
        default: break;
        }
    }

    /** Next; on a compact card's action step not done yet, Skip, which also runs the step's own
     *  fallback (`skip`, the provider's: the sample image opened for "open an image"). */
    function nextOrSkip() {
        const step = S.engine.current();
        const impl = providers.get(S.provider);
        const fallback = compact() && step && step.skip && !S.engine.isDone(step.id)
            && impl && typeof impl.skip === "function";
        const ref = S.ref;
        api.next();
        if (fallback) {
            flushSaves();
            call(impl.skip, ref, step);
        }
    }

    function showMe() {
        const step = S.engine.current();
        if (!step) return;
        S.arrive = true;
        reveal(step, activeHost(step.host));
    }

    function startFromIntro() {
        const { guide, progress, state } = S;
        S.intro = null;
        S.engine = global.PlexoraGuideEngine.create(guide, progress, engineOptions(null));
        queueOps([{ op: "start", guide: guide.id }]);
        S.dirty = true;
        S.arrive = true;
        S.revealPending = true;
        handle(S.engine.apply(state, clock.now()), false);
        announceStep();
        layoutSoon("open");
    }

    function declineIntro(never) {
        const impl = providers.get(S.provider);
        const guide = S.guideId;
        const { provider, ref } = S;
        queueOps([{ op: "offered", guide }]);
        flushSaves();
        // A provider with offers of its own (one per tutorial) turns off just
        // this one; otherwise "Don't show" is the one global switch.
        if (never && impl && typeof impl.decline === "function") call(impl.decline, ref, guide, true);
        else if (never) prefs.set({ auto: false });
        teardown();
        emit("exit", { guide, provider, ref, finished: false, declined: never ? "never" : "later" });
    }

    // -- prefs --------------------------------------------------------------------

    const prefs = {
        /** `{auto}`: whether a guide is offered by itself. Never rejects. */
        get() {
            if (typeof global.fetch !== "function") return Promise.resolve(prefsCache || { auto: true });
            return Promise.resolve(global.fetch(url("guide_prefs")))
                .then((response) => (response && response.ok ? response.json() : null))
                .then((body) => {
                    prefsCache = { auto: !(body && body.auto === false) };
                    return { ...prefsCache };
                })
                .catch(() => ({ ...(prefsCache || { auto: true }) }));
        },
        set(patch) {
            const next = { ...(prefsCache || { auto: true }) };
            if (patch && typeof patch.auto === "boolean") next.auto = patch.auto;
            prefsCache = next;
            if (S) { S.dirty = true; layoutSoon(); }
            if (typeof global.fetch !== "function") return Promise.resolve({ ...next });
            return Promise.resolve(global.fetch(url("guide_prefs"), {
                method: "PUT",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ auto: next.auto }),
            })).then((response) => (response && response.ok ? response.json() : null))
                .then((body) => {
                    if (body && body.prefs) prefsCache = { auto: body.prefs.auto !== false };
                    return { ...prefsCache };
                })
                .catch(() => ({ ...prefsCache }));
        },
    };

    // -- public -------------------------------------------------------------------

    function session() {
        if (!S || S.intro) return null;
        const engine = S.engine;
        const step = engine ? engine.current() : null;
        // Enough for a host to draw its own way back in (a browser of stages,
        // a progress ring) without reaching into the engine.
        return { provider: S.provider, ref: S.ref, guide: S.guideId,
                 step: engine ? engine.currentId() : null, hidden: Boolean(S.hidden),
                 stepInfo: step ? { id: step.id, title: step.title || "", host: step.host || null,
                                    complete: step.complete || null, stage: step.stage ? step.stage.id || step.stage : null } : null,
                 outline: engine ? engine.outline() : [],
                 progress: engine ? engine.progressOf() : { done: 0, total: 0 } };
    }

    function act(kind, payload) {
        if (!S || !S.engine || S.intro) return;
        handle(S.engine.event(kind, payload || {}, clock.now()));
    }

    const api = {
        host(id, adapter) {
            hosts.set(id, adapter || {});
            if (S && S.engine) {
                surfaced = null;
                S.dirty = true;
                layoutSoon("host");
            }
            return () => {
                if (hosts.get(id) !== adapter) return;
                hosts.delete(id);
                if (surfaced === id) surfaced = null;
                const mount = call(adapter && adapter.mount);
                if (overlay && mount && mount.contains && mount.contains(overlay.layer)) overlay.layer.remove();
                if (S) { S.dirty = true; layoutSoon("host"); }
            };
        },

        /** Names a guide's `target.anchor` may use on `host` ("*" for any). */
        anchors(host, map) {
            if (!host || !map || typeof map !== "object") return () => {};
            if (!anchorMaps.has(host)) anchorMaps.set(host, []);
            anchorMaps.get(host).push(map);
            if (S) layoutSoon("anchors");
            return () => {
                const list = anchorMaps.get(host) || [];
                const at = list.indexOf(map);
                if (at >= 0) list.splice(at, 1);
            };
        },

        /** How to reach `host` from a page that has no travel of its own for it. */
        route(host, fn) {
            if (!host || typeof fn !== "function") return () => {};
            routes.set(host, fn);
            return () => { if (routes.get(host) === fn) routes.delete(host); };
        },

        provider(name, impl) {
            providers.set(name, impl || {});
            if (wantResume && wantResume.provider === name) {
                const args = wantResume;
                wantResume = null;
                api.resume(args.provider, args.ref, args.guide);
            }
            return () => { if (providers.get(name) === impl) providers.delete(name); };
        },

        start(providerName, ref, guideId, opts = {}) {
            return open(providerName, ref, guideId, { ...opts, mode: "start" });
        },

        /** The automatic offer: an intro card (what is already done, where it
         *  would start) with Start / Not now / Don't show automatically. */
        offer(providerName, ref, guideId) {
            if (S && !S.intro) return Promise.resolve(false);
            return open(providerName, ref, guideId, { mode: "offer" });
        },

        resume(providerName, ref, guideId) {
            const note = providerName ? { provider: providerName, ref, guide: guideId } : readNote();
            if (!note) return Promise.resolve(false);
            if (S && S.provider === note.provider && sameRef(S.ref, note.ref) && S.guideId === note.guide) {
                S.dirty = true;
                layoutSoon("resume");
                return Promise.resolve(true);
            }
            if (!providers.has(note.provider)) {
                wantResume = note;
                return Promise.resolve(false);
            }
            const saved = readNote();
            const same = saved && saved.provider === note.provider && sameRef(saved.ref, note.ref) && saved.guide === note.guide;
            // The note is written on every step and as the page goes; the
            // server's copy can trail it by a save, so the note's step wins.
            return open(note.provider, note.ref, note.guide, { mode: "resume", hidden: same ? saved.hidden : undefined,
                                                               at: same && saved.step ? saved.step : null });
        },

        push(providerName, ref, state) {
            if (!S || !S.engine || S.provider !== providerName || !sameRef(S.ref, ref) || !state) return false;
            if (state.guide && state.guide !== S.guideId) return false;
            S.state = state;
            if (state.plan && S.guide && S.guide.plan && state.plan !== S.guide.plan) replan(state);
            if (S.intro) {
                S.engine.apply(state, clock.now());
                S.intro = introModel();
                S.dirty = true;
                layoutSoon("state");
                return true;
            }
            handle(S.engine.apply(state, clock.now()));
            return true;
        },

        signal(name, detail) {
            if (!S || !S.engine || S.intro) return;
            handle(S.engine.event("signal", { name, detail }, clock.now()));
            refetch();
        },

        /** Lay the card out again: the page under it changed without a load (the app's router
         *  swapped the viewer for the home page), so the host it is on may have come or gone. */
        relayout() {
            if (!S) return;
            S.dirty = true;
            S.arrive = true;
            S.revealPending = true;
            lastRect = null;
            layoutSoon("route");
        },
        next: () => act("next"),
        prev: () => act("prev"),
        skip: () => act("skip"),
        // A step id, or `{stage}` for the first step of a stage not yet done.
        goto: (to) => act("goto", to && typeof to === "object" ? to : { stepId: to }),
        choose: (stage, option) => act("choose", { stage, option }),

        hide() {
            if (!S || S.hidden || S.intro) return;
            S.hidden = true;
            queueOps([{ op: "hide", hidden: true }]);
            if (overlay) overlay.hideCard();
            writeNote();
            layoutSoon("hide");
            emit("hide", session());
        },

        show() {
            if (!S || S.intro) return;
            const was = S.hidden;
            S.hidden = false;
            S.dirty = true;
            S.arrive = true;
            S.revealPending = true;
            if (was) queueOps([{ op: "hide", hidden: false }]);
            writeNote();
            layoutSoon("show");
            emit("show", session());
        },

        exit() {
            if (!S) return;
            if (S.intro) { declineIntro(false); return; }
            const guide = S.guideId;
            const { provider, ref } = S;
            queueOps([{ op: "exit", guide }]);
            flushSaves();
            clearNote();
            teardown();
            emit("exit", { guide, provider, ref, finished: false });
        },

        restart() {
            if (!S || !S.engine || S.intro) return;
            queueOps([{ op: "restart", guide: S.guideId }]);
            S.engine = global.PlexoraGuideEngine.create(S.guide, null, engineOptions(null));
            S.hidden = false;
            S.dirty = true;
            S.arrive = true;
            S.revealPending = true;
            handle(S.engine.apply(stateAfterRestart(S.guideId), clock.now()));
            announceStep();
        },

        owns: (node) => ownsNode(node),

        /** Write the session note and send queued progress now (a page that
         *  is about to go). */
        flush() {
            writeNote();
            return flushSaves();
        },

        session,

        /** What an assistant would need to know about where the user is. */
        snapshot() {
            if (!S || !S.engine) return null;
            const engine = S.engine;
            const step = engine.current();
            const outline = engine.outline();
            const path = engine.path();
            const text = (step && step.text) || {};
            return {
                provider: S.provider,
                ref: S.ref,
                guide: { id: S.guideId, title: S.guide.title || "", summary: S.guide.summary || "",
                         version: S.guide.version || null },
                step: step ? {
                    id: step.id, title: engine.fill(step.title), host: step.host, stage: step.stage,
                    text: Object.fromEntries(Object.entries(text).map(([k, v]) => [k, engine.fill(v)])),
                    status: engine.statusOf(step.id),
                } : null,
                outline: outline.map((s) => ({ id: s.id, title: s.title, status: s.status, steps: s.steps,
                                               reason: s.reason, outdated_reason: s.outdated_reason,
                                               chosen: s.choose ? s.choose.chosen : null })),
                facts: { ...((S.state && S.state.facts) || {}) },
                done: path.filter((id) => engine.isDone(id)),
                skipped: path.filter((id) => engine.statusOf(id) === "skipped"),
                outdated: outline.filter((s) => s.outdated).map((s) => s.id),
                progress: engine.progressOf(),
                hidden: Boolean(S.hidden),
            };
        },

        on(name, fn) {
            if (typeof fn !== "function") return () => {};
            if (!listeners.has(name)) listeners.set(name, []);
            listeners.get(name).push(fn);
            return () => {
                const list = listeners.get(name) || [];
                const at = list.indexOf(fn);
                if (at >= 0) list.splice(at, 1);
            };
        },

        prefs,
        //: The facade's clock, replaceable by a probe.
        _clock: clock,
    };

    global.PlexoraGuide = api;
    if (typeof globalThis !== "undefined" && globalThis !== global) globalThis.PlexoraGuide = api;

    // Plugin scripts load before this deferred one: what they queued runs now,
    // and later pushes run at once.
    const queued = global.PlexoraGuideReady;
    global.PlexoraGuideReady = { push: (fn) => { if (typeof fn === "function") call(fn, api); } };
    if (Array.isArray(queued)) for (const fn of queued) global.PlexoraGuideReady.push(fn);
    try {
        if (typeof global.dispatchEvent === "function" && typeof global.CustomEvent === "function") {
            global.dispatchEvent(new global.CustomEvent("plexora:guide-ready"));
        }
    } catch (error) {
        // No events in a bare runtime.
    }
})(typeof window !== "undefined" ? window : globalThis);
