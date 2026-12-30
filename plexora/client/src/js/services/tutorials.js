/**
 * tutorials.js -- `window.PlexoraTutorials`, Plexora's Guided Tutorials on the page.
 *
 * The walkthroughs themselves are data on the server (plexora/server/tutorials.py: core's in
 * plexora/tutorials/, a plugin's beside its code). This file is what runs them in the app, on the engine,
 * card and spotlight the Analyze notebook's guided analysis already uses (services/guide.js):
 *
 * - THE PROVIDER "plexora": loads a tutorial resolved for this page, saves progress (settings.json), and
 *   works out which steps are done -- here, because only the page sees the user act. A step completes by
 *   a click on its target (`complete.on`), by an app event (`complete.event`, turned into the engine's
 *   `signal:ev:<name>` while that step is current), or by a fact (`complete.fact`, a named question the
 *   page answers: "is a mask shown"). A fact already true when a tutorial starts marks the step as done
 *   before the user arrives, so the tour starts at what they have not done yet.
 * - THE HOSTS: the viewer, the home page, Samples and Settings. A plugin page registers its own.
 * - REVEAL: what a step opens on its way in (a tool, the sidebar, a layer card, a menu); a plugin adds
 *   its own names (`reveal("gating.threshold", fn)`).
 * - OFFERS: for a newcomer only (`flaskVariables.tutorials.existing === false`, decided once by
 *   server/tutorials.py newcomer_decision): their first viewer visit, and the first open of a tool that has
 *   a tutorial, show a small offer card (Start / Not now / Don't show again); the tool-setup walk starts
 *   with the first requirements form. Only tutorials Plexora had when they started (`offers`): one an
 *   update adds is never pushed. An offer is shown once, one at a time, never over a dialog or a running
 *   tutorial, never with the switch off. Someone returning -- after an update, on another machine, in the
 *   website after the app -- is never offered anything.
 * - ENTRY POINTS: Help > Guided Tutorials (the browser, views/tutorialBrowser.js, loaded on first use),
 *   a compass button on each tool card that has a tutorial, `start(id)` for anyone (Plexora AI included).
 *
 *   PlexoraTutorials.start(id, {at})          open a tutorial (on step `at`)
 *   PlexoraTutorials.browse({query})          the Guided Tutorials browser
 *   PlexoraTutorials.catalog({fresh})         -> Promise<{tutorials, active, auto}>
 *   PlexoraTutorials.find(text)               -> Promise<[{id, title, step, score}]>
 *   PlexoraTutorials.fact(name, fn)           a named question a step can wait for
 *   PlexoraTutorials.reveal(name, fn)         a way in a step can ask for
 *   PlexoraTutorials.entry(mount, id, opts)   a compact launch button for one tutorial
 *   PlexoraTutorials.discover({id, target, title, text, tutorial})   a one-time "new here" prompt
 *
 * Nothing here writes the user's data: a tutorial points and explains, and the user acts. A tutorial that
 * starts on the viewer remembers the channels as they were, and its last card offers to put them back.
 *
 * Classic script, deferred, after services/guide.js: `window.PlexoraTutorials`.
 */
(function (global) {
    "use strict";

    const PROVIDER = "plexora";
    //: The provider's ref: tutorials are per user, not per project, so one ref everywhere.
    const REF = "app";
    const FIRST_RUN = "core.getting-started";
    //: The walk through a tool's first questions (requirementsModal.js), started when that form first shows.
    const TOOL_SETUP = "core.tool-setup";
    //: Bring in your data: the home page's Guide and the import dialog's compass open its card.
    const IMPORT_GUIDE = "core.import";
    const OFFER_DELAY_MS = 1200;
    const FACT_POLL_MS = 1000;
    const SNAPSHOT_KEY = "plexora:tutorial-view";
    const OFFERED_KEY = "plexora:tutorial-offered-here";

    const facts = new Map();
    const reveals = new Map();
    let guide = null;              // PlexoraGuide, once it is ready
    let current = null;            // the resolved tutorial on screen: {guide, byId}
    let catalogCache = null;
    let catalogAt = 0;
    let bridge = null;             // {name, target, fn}: the event the current step waits for
    let factTimer = null;
    let pushTimer = null;
    let offerTimer = null;
    let endCard = null;
    let discoverCard = null;

    const doc = () => global.document;
    const fv = () => (global.flaskVariables && global.flaskVariables.tutorials) || {};

    function url(path) {
        return typeof global.plexoraUrl === "function" ? global.plexoraUrl(path) : `/${path}`;
    }

    function datasource() {
        return (global.flaskVariables && global.flaskVariables.datasource) || "";
    }

    function withDs(path) {
        const ds = datasource();
        return ds ? `${path}${path.includes("?") ? "&" : "?"}ds=${encodeURIComponent(ds)}` : path;
    }

    async function request(method, path, body) {
        const init = { method, headers: {}, credentials: "same-origin" };
        if (body !== undefined) {
            init.headers["Content-Type"] = "application/json";
            init.body = JSON.stringify(body);
        }
        const response = await global.fetch(url(path), init);
        let payload = null;
        try { payload = await response.json(); } catch (error) { payload = null; }
        if (!response.ok || (payload && payload.success === false)) {
            const error = new Error((payload && payload.error) || `HTTP ${response.status}`);
            error.status = response.status;
            throw error;
        }
        return payload || {};
    }

    function isMac() {
        const nav = global.navigator || {};
        const platform = (nav.userAgentData && nav.userAgentData.platform) || nav.platform || "";
        return /mac|iphone|ipad/i.test(platform);
    }

    //: The keys a tutorial names, as this keyboard prints them.
    function keyWords() {
        return isMac() ? { mod: "⌘", alt: "⌥", shift: "⇧" } : { mod: "Ctrl", alt: "Alt", shift: "Shift" };
    }

    function fillKeys(value, words) {
        return typeof value === "string" ? value.replace(/\{(mod|alt|shift)\}/g, (_, k) => words[k]) : value;
    }

    /** Every string in a resolved tutorial with {mod}, {alt} and {shift} filled. */
    function fillAll(node, words) {
        if (Array.isArray(node)) return node.map((x) => fillAll(x, words));
        if (node && typeof node === "object") {
            const out = {};
            for (const [k, v] of Object.entries(node)) out[k] = fillAll(v, words);
            return out;
        }
        return fillKeys(node, words);
    }

    function quiet(fn, fallback) {
        try {
            return fn();
        } catch (error) {
            return fallback;
        }
    }

    function shown(node) {
        if (!node || !node.isConnected || node.hidden) return false;
        const rect = node.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
    }

    function dialogOpen() {
        return Boolean(quiet(() => doc().querySelector("dialog[open]"), null))
            || Boolean(quiet(() => global.PlexoraConfirm && global.PlexoraConfirm.modalOpen(), false));
    }

    // -- facts ------------------------------------------------------------------

    function factValue(name) {
        const fn = facts.get(name);
        return Boolean(fn && quiet(fn, false));
    }

    /** The engine's state, as this page sees it now. A step marked done stays met: a fact is "has this
     *  happened", and the engine should never take back a tick the user earned. */
    function computeState() {
        if (!current) return null;
        const marks = (current.progress && current.progress.guides && current.progress.guides[current.guide.id]
            && current.progress.guides[current.guide.id].steps) || {};
        const steps = {};
        const stages = {};
        for (const stage of current.guide.stages) {
            stages[stage.id] = { available: true, reason: "", link_stage: null, done: false, outdated: false,
                                 outdated_reason: "", options: {} };
            for (const step of stage.steps) {
                const complete = step.complete || {};
                const met = Boolean(complete.fact && (factValue(complete.fact)
                    || (marks[step.id] && marks[step.id].s === "done")));
                steps[step.id] = { met, skip: false, failed: false, basis: null };
            }
        }
        return { rev: 0, guide: current.guide.id, facts: {}, steps, stages, cells: {}, bindings: {}, live: {},
                 plan: current.guide.plan };
    }

    /** Hand the engine a fresh state soon (several reasons in one frame are one push). */
    function pushSoon() {
        if (!guide || !current || pushTimer !== null) return;
        pushTimer = global.setTimeout(() => {
            pushTimer = null;
            const state = computeState();
            if (state) guide.push(PROVIDER, REF, state);
        }, 60);
    }

    function stepById(id) {
        return current && current.byId.get(id);
    }

    function currentStep() {
        const s = guide && guide.session();
        return s && s.provider === PROVIDER ? stepById(s.step) : null;
    }

    // -- the event a step waits for ----------------------------------------------

    function matches(detail, want) {
        if (!want || !Object.keys(want).length) return true;
        if (!detail || typeof detail !== "object") return false;
        return Object.entries(want).every(([key, value]) => String(detail[key]) === String(value));
    }

    function unbridge() {
        if (!bridge) return;
        bridge.target.removeEventListener(bridge.name, bridge.fn);
        bridge = null;
    }

    /** Listen for the current step's event, and only that, while it is current. Core's ChannelList events
     *  (CHANNEL_SELECT, BRUSH_MOVE ...) are dispatched on the body; `plexora:*` ones on the window. */
    function rebridge() {
        const step = currentStep();
        const complete = (step && step.complete) || {};
        const name = complete.event || null;
        if (bridge && bridge.name === name && bridge.step === (step && step.id)) return;
        unbridge();
        if (!name) return;
        const target = /^[A-Z]/.test(name) ? doc().body : global;
        if (!target) return;
        const fn = (event) => {
            if (!matches(event && event.detail, complete.detail)) return;
            guide.signal(`ev:${name}`, event && event.detail);
        };
        target.addEventListener(name, fn);
        bridge = { name, target, fn, step: step.id };
    }

    /** While the current step waits on a fact, ask it once a second (a fact can turn true with no event
     *  anyone dispatches: the user zooms, a mask finishes loading). */
    function repoll() {
        if (factTimer !== null) global.clearInterval(factTimer);
        factTimer = null;
        const step = currentStep();
        if (!step || !(step.complete && step.complete.fact)) return;
        factTimer = global.setInterval(() => {
            if (doc().hidden) return;
            const s = guide.session();
            if (!s || s.hidden || s.provider !== PROVIDER) return;
            pushSoon();
        }, FACT_POLL_MS);
    }

    // -- the provider -------------------------------------------------------------

    function indexOf(resolved) {
        const byId = new Map();
        for (const stage of resolved.stages || []) for (const step of stage.steps || []) byId.set(step.id, step);
        return byId;
    }

    const provider = {
        catalog: () => catalog(),
        async load(ref, id, opts = {}) {
            const answer = await request("GET", withDs(`tutorials/${encodeURIComponent(id)}`));
            const resolved = fillAll(answer.guide, keyWords());
            const steps = indexOf(resolved).size;
            const item = await catalogItem(id);
            const minutes = item && item.minutes;
            resolved.meta = [minutes ? `About ${minutes} minutes` : "", steps ? `${steps} steps` : ""]
                .filter(Boolean).join(" · ");
            current = { guide: resolved, byId: indexOf(resolved), progress: answer.progress };
            const state = computeState();
            return { guide: resolved, progress: answer.progress, state };
        },
        async save(ref, ops) {
            const answer = await request("PUT", "tutorials", { ops });
            if (current && answer.progress) current.progress = answer.progress;
            catalogCache = null;
            return answer;
        },
        state: () => Promise.resolve(computeState()),
        /** Started again: the steps marked done in the last run no longer count (the server forgets
         *  them when the restart it was sent arrives). */
        reset(ref, id) {
            const entry = current && current.progress && current.progress.guides && current.progress.guides[id];
            if (entry) entry.steps = {};
            return computeState();
        },
        skip(ref, step) {
            const name = step && step.skip;
            const fn = name && (CORE_SKIPS[name] || reveals.get(name));
            if (typeof fn === "function") Promise.resolve(fn()).catch((error) => console.error(error));
        },
        decline(ref, id, never) {
            if (!never) return;
            request("PUT", "tutorials", { ops: [{ op: "never", guide: id }] }).catch(() => {});
            catalogCache = null;
        },
    };

    async function catalog(opts = {}) {
        const fresh = opts.fresh || !catalogCache || Date.now() - catalogAt > 30000;
        if (fresh) {
            catalogCache = await request("GET", withDs("tutorials"));
            catalogAt = Date.now();
        }
        return catalogCache;
    }

    async function catalogItem(id) {
        try {
            const all = await catalog();
            return (all.tutorials || []).find((t) => t.id === id) || null;
        } catch (error) {
            return null;
        }
    }

    // -- reveal -------------------------------------------------------------------

    function wait(ms) {
        return new Promise((resolve) => global.setTimeout(resolve, ms));
    }

    async function openMenu(which) {
        const toggle = doc().getElementById(`navbar${which.charAt(0).toUpperCase()}${which.slice(1)}Dropdown`);
        if (!toggle) return;
        const menu = toggle.parentElement && toggle.parentElement.querySelector(".dropdown-menu");
        if (menu && menu.classList.contains("show")) return;
        toggle.click();
        await wait(120);
    }

    const CORE_REVEALS = {
        /** The selected channel's colour picker, open (a step about its colours, entered by Back). */
        async swatch() {
            // Open already when its button says so (the popover's is-open class comes a frame later).
            const button = doc().querySelector("#channel_slot_list .channel-slot.is-selected .channel-color-swatch");
            if (!button || button.getAttribute("aria-expanded") === "true") return;
            button.click();
            await wait(200);
        },
        async tool(name) {
            const loader = global.PlexoraToolLoader;
            if (!loader || !name) return;
            if (loader.activeTool && loader.activeTool() === name) return;
            await loader.openTool(name);
            await wait(250);
        },
        sidebar() {
            const body = doc().getElementById("bodyDiv");
            if (body && body.classList.contains("sidebar-collapsed")) {
                const expand = doc().getElementById("sidebar_expand_button");
                if (expand) expand.click();
            }
        },
        layer(id) {
            const manager = global.PlexoraLayerManager;
            if (manager && typeof manager.setCollapsed === "function") manager.setCollapsed(id || "__image__", false);
        },
        menu: (which) => openMenu(which || "file"),
        histogram() {
            const sidebar = global.__plexora && global.__plexora.viewerSidebar;
            const pop = doc().querySelector(".channel-histogram-popover");
            if (sidebar && typeof sidebar.openHistogram === "function" && !(pop && pop.classList.contains("is-open"))) {
                sidebar.openHistogram();
            }
        },
        minimap() {
            const map = quiet(() => global.__plexora.seaDragonViewer.miniMap, null);
            if (map && typeof map.expand === "function") map.expand();
        },
        bookmarks() {
            const tray = quiet(() => global.__plexora.bookmarkTray, null);
            if (tray && typeof tray.setOpen === "function" && !tray.open) tray.setOpen(true);
        },
        // The sample's file fetched into its folder (not imported), so Browse finds it there.
        sample: () => { prefetchSample(); },
        // The home page's file browser, for a step inside it reached without pressing Browse (a reload).
        async browse() {
            const go = doc().getElementById("quick_view_go");
            if (!go || doc().querySelector("dialog[open]") || Date.now() - browsePressedAt < 3000) return;
            await prefetchSample();
            if (!doc().querySelector("dialog[open]")) go.click();
        },
        /** Settings > Account, and with `connect`, `key` or `file` that way of adding a licence. */
        async license(mode) {
            const tab = doc().querySelector('#settings_rail [data-section="license"]');
            if (tab && !tab.classList.contains("is-active")) tab.click();
            const option = mode ? doc().querySelector(`.license-switch-option[data-license-mode="${mode}"]`) : null;
            if (option && !option.classList.contains("is-active")) option.click();
            await wait(80);
        },
    };

    //: What Skip does besides moving on (a step's `skip`); a plugin's are registered with reveal().
    const CORE_SKIPS = {
        sample: () => sample.open({}),
    };

    /** Close the navbar menus a step does not ask for (one an earlier step opened). */
    function closeMenusBut(list, target) {
        // A menu the user opened for this step (its target is in it, or is it) stays open.
        const spec = target || {};
        let node = null;
        if (spec.guide) node = doc().querySelector(`[data-guide="${spec.guide}"]`);
        else if (spec.anchor && typeof CORE_ANCHORS[spec.anchor] === "string") node = doc().querySelector(CORE_ANCHORS[spec.anchor]);
        const keep = new Set((list || []).filter((x) => String(x).startsWith("menu:"))
            .map((x) => `navbar${String(x).slice(5).charAt(0).toUpperCase()}${String(x).slice(6)}Dropdown`));
        for (const menu of Array.from(doc().querySelectorAll("#topBar .dropdown-menu.show"))) {
            const toggle = menu.parentElement && menu.parentElement.querySelector("[data-bs-toggle='dropdown']");
            if (toggle && keep.has(toggle.id)) continue;
            if (node && (menu === node || menu.contains(node))) continue;
            closeMenu(menu, toggle);
        }
    }

    /** Close one navbar menu outright. Not by clicking its toggle: a menu left open on a page the router
     *  kept (the viewer, swapped back in) is one Bootstrap no longer thinks open, and a click opens it. */
    function closeMenu(menu, toggle) {
        const Dropdown = global.bootstrap && global.bootstrap.Dropdown;
        const instance = toggle && Dropdown && Dropdown.getInstance ? Dropdown.getInstance(toggle) : null;
        if (instance && typeof instance.hide === "function") instance.hide();
        menu.classList.remove("show");
        if (toggle) {
            toggle.classList.remove("show");
            toggle.setAttribute("aria-expanded", "false");
        }
    }

    async function runReveal(list) {
        for (const item of list || []) {
            const [kind, arg] = String(item).split(/:(.*)/s);
            const fn = CORE_REVEALS[kind] || reveals.get(item) || reveals.get(kind);
            if (typeof fn !== "function") continue;
            try {
                await fn(arg || "");
            } catch (error) {
                console.error(`tutorials: reveal ${item} failed`, error);
            }
        }
    }

    // -- hosts ----------------------------------------------------------------------

    function navBottom() {
        const nav = doc().getElementById("topBar");
        return nav ? Math.max(0, nav.getBoundingClientRect().bottom) : 0;
    }

    function popups() {
        return Array.from(doc().querySelectorAll(".plx-menu, .dropdown-menu.show, .plx-toast-host, .plx-bookmark-tray, "
            + ".marker-combobox-menu.is-open, .color-swatch-popover.is-open"))
            .filter((node) => shown(node) && !(guide && guide.owns(node)));
    }

    function routeTo(href, text, label) {
        return { text, label, go: () => {
            if (guide) guide.flush();
            if (global.PlexoraRouter && typeof global.PlexoraRouter.canRoute === "function"
                && global.PlexoraRouter.canRoute(href)) global.PlexoraRouter.go(href);
            else global.location.href = href;
        } };
    }

    function baseHost(active, extra = {}) {
        return {
            active,
            mount: () => doc().body,
            root: () => doc().body,
            reveal: (target, ctx) => {
                const list = (ctx && ctx.step && ctx.step.reveal) || [];
                closeMenusBut(list, target);
                return runReveal(list);
            },
            obstacles: popups,
            // Never dimmed by the spotlight: open menus and an open dialog the step is in.
            keep: () => [...popups(), ...Array.from(doc().querySelectorAll('dialog[open], [class$="-popover"]'))
                .filter((n) => shown(n) && !(guide && guide.owns(n)))].map(boxOf),
            insets: () => ({ top: navBottom(), right: 0, bottom: 0, left: 0 }),
            pillMount: () => null,
            z: 1090,
            ...extra,
        };
    }

    // A page is here when its own element is on screen: the router keeps a page it swapped out in
    // the document, hidden (appRouter.js).
    const onPage = (id) => () => {
        const node = doc().getElementById(id);
        if (!shown(node)) return false;
        const style = global.getComputedStyle ? global.getComputedStyle(node) : null;
        return !style || style.visibility !== "hidden";
    };

    // The viewer is on screen, not merely in the page: going home inside the app keeps the last
    // image's viewer in the document, hidden by the router (appRouter.js: `plexora-view-hidden` on
    // #container, which makes it visibility: hidden) under the home page's landing.
    const onViewer = () => {
        const image = doc().getElementById("openseadragon_wrapper");
        if (!image) return false;
        const host = doc().getElementById("container");
        if (host && host.classList.contains("plexora-view-hidden")) return false;
        const style = global.getComputedStyle ? global.getComputedStyle(image) : null;
        return !style || (style.visibility !== "hidden" && style.display !== "none");
    };

    function inTopBar(node) {
        const bar = doc().getElementById("topBar");
        return Boolean(node && bar && bar.contains(node));
    }

    /** The guide's mark, the same on every guide card (guideOverlay.js draws it). */
    function brandMark() {
        const overlay = global.PlexoraGuideOverlay;
        if (overlay && typeof overlay.brand === "function") return overlay.brand(doc());
        return el("div", "plx-guide-brand", "Plexora Guide");
    }

    function boxOf(node) {
        const r = node.getBoundingClientRect();
        return { left: r.left, top: r.top, width: r.width, height: r.height };
    }

    /** A two-handle range's drags, for the hand to show (`gesture: range`): the low handle left (more of
     *  the faint background shows), then the high handle left (the channel gets brighter). Read from the
     *  range's fill, which runs from one handle to the other. */
    function rangeDrags(node) {
        const rail = node && node.querySelector ? node.querySelector(".plx-slider-rail") : null;
        const fill = node && node.querySelector ? node.querySelector(".plx-slider-fill") : null;
        if (!rail || !fill) return null;
        const r = rail.getBoundingClientRect();
        const f = fill.getBoundingClientRect();
        if (!r.width) return null;
        const y = r.top + r.height / 2;
        const reach = Math.max(28, r.width * 0.22);
        const low = f.left;
        const high = f.right;
        return [
            { from: { x: low, y }, to: { x: Math.max(r.left + 2, low - reach), y }, label: "More background" },
            { from: { x: high, y }, to: { x: Math.max(low + 18, high - reach), y }, label: "Brighter" },
        ];
    }

    function viewerHost() {
        const host = baseHost(onViewer);
        return baseHost(onViewer, {
            gesture: (kind, node) => (kind === "range" ? rangeDrags(node) : null),
            // The tissue image is never dimmed: its colours are the data.
            keep: () => {
                const image = doc().getElementById("openseadragon_wrapper");
                return [...host.keep(), ...(image && shown(image) ? [boxOf(image)] : [])];
            },
            // The viewer's floating controls stay readable: the card goes around them.
            // Not the overview map: a card may cover it (it is the only room beside the cell
            // controls). Nothing of the viewer's for a card about the navbar, which sits under it.
            obstacles: (node) => (inTopBar(node) ? popups() : [...popups(), ...Array.from(doc().querySelectorAll(
                "[data-viewer-furniture], [data-canvas-dock], .viewer-nav-controls"))
                .filter((n) => shown(n) && !(guide && guide.owns(n))
                        && !n.closest("#viewer_mini_map") && !n.querySelector("#viewer_mini_map"))]),
            // A card about a sidebar control sits beside the sidebar, never on it; one about the
            // navbar may sit over the sidebar, under its menu.
            insets: (node) => {
                const side = doc().getElementById("viewer_sidebar");
                const left = !inTopBar(node) && side && side.offsetWidth
                    ? Math.max(0, side.getBoundingClientRect().right) : 0;
                return { top: navBottom(), right: 0, bottom: 0, left };
            },
        });
    }

    function registerHosts() {
        guide.host("viewer", viewerHost());
        guide.host("home", baseHost(onPage("quick_view_card")));
        guide.host("samples", baseHost(onPage("dataset-create")));
        guide.host("settings", baseHost(onPage("settings_rail")));
        // How to get to each page from another. The viewer is a project: from elsewhere the user picks one.
        guide.route("home", () => routeTo(url(""), "This part is on the home page.", "Go to the home page"));
        guide.route("samples", () => routeTo(url("open_project"), "This part is on the Samples page.", "Open Samples"));
        guide.route("settings", () => routeTo(url("settings"), "This part is in Settings.", "Open Settings"));
        guide.route("viewer", () => {
            const last = quiet(() => JSON.parse(global.sessionStorage.getItem(LAST_PROJECT_KEY)), null);
            if (last && last.href) {
                const route = routeTo(last.href, "This part is in the image viewer.", `Open ${last.name}`);
                const go = route.go;
                // The project may have been deleted since: then the example, opened again (re-imported,
                // or downloaded again when its files went too), never a page that is not there.
                route.go = async () => {
                    if (await projectExists(last.href)) return go();
                    quiet(() => global.sessionStorage.removeItem(LAST_PROJECT_KEY));
                    // A download that fails says so on its own card; only with no example at all, Samples.
                    if (sample.available()) sample.open({});
                    else global.location.href = url("open_project");
                };
                return route;
            }
            if (sample.available()) {
                return { text: "This part is in the image viewer, on an image.", label: "Open the example",
                         go: () => { if (guide) guide.flush(); sample.open({}); } };
            }
            return routeTo(url("open_project"), "This part is in the image viewer: open an image first.", "Open Samples");
        });
        guide.anchors("*", CORE_ANCHORS);
    }

    /**
     * Core's controls by stable name, for `target: {anchor: ...}`. Most of these are built by script (the
     * channel rows, the contrast bar, the minimap), so a `data-guide` attribute would have to be set in a
     * dozen builders; one table here is the single place to follow a renamed control, and
     * tests/test_tutorials.py checks every id and class in it still occurs in the sources. A static
     * control in a template carries `data-guide` instead (`target: {guide: ...}`).
     */
    const CORE_ANCHORS = {
        "viewer.canvas": "#openseadragon_wrapper",
        "viewer.sidebar": "#viewer_sidebar",
        "viewer.zoom": ".viewer-nav-controls",
        "viewer.minimap": "#viewer_mini_map",
        "viewer.project": "#viewer_project_label",
        "channels.list": "#channel_slot_list",
        "channels.selected": "#channel_slot_list .channel-slot.is-selected",
        "channels.other": () => Array.from(doc().querySelectorAll("#channel_slot_list .channel-slot"))
            .find((row) => !row.classList.contains("is-selected") && shown(row)) || null,
        "channels.eye": "#channel_slot_list .channel-slot.is-selected .channel-slot-eye",
        "channels.name": "#channel_slot_list .channel-slot.is-selected .marker-combobox",
        "channels.color": "#channel_slot_list .channel-slot.is-selected .color-swatch-mount",
        "channels.green": '.color-swatch-popover.is-open .color-swatch-option[title="Green"]',
        "requirements.form": "dialog.requirements-modal[open] .requirements-body",
        "requirements.continue": 'dialog.requirements-modal[open] [data-action="save"]',
        "channels.auto": "#channel_slot_list .channel-slot.is-selected .channel-slot-auto",
        "channels.contrast": "#viewer_sidebar .channel-contrast",
        "channels.slider": "#viewer_sidebar .channel-contrast .channel-contrast-range",
        "channels.histogram": "#viewer_sidebar .channel-contrast .channel-contrast-hist",
        "channels.step": "#viewer_sidebar .channel-contrast .channel-contrast-next",
        "channels.add": "#add_channel_button",
        "layers.image": '[data-layer-card="__image__"]',
        "layers.add": "#layer_add_button",
        "layers.opacity": '[data-layer-card="__image__"] .layer-opacity-trigger',
        "layers.menu": '[data-layer-card="__image__"] .layer-card-menu',
        "depth.volume": '#viewer_depth_strip [data-depth-mode="volume"]',
        "depth.sections": '#viewer_depth_strip [aria-label="Sections"]',
        "time.frame": '#viewer_timeline [role="slider"]',
        "ai.launcher": ".plx-ai-launcher",
        "ai.note": "#plx_ai_context_input",
        "cells.control": "#cell_display_control",
        "cells.outlines": '#cell_display_control [data-cell-mode="outlines"]',
        "cells.add": "#cell_data_cta",
        "bookmarks.button": "#viewer_bookmark_button",
        "bookmarks.save": ".plx-bookmark-tray .plx-bookmark-save",
        "nav.file": "#navbarFileDropdown",
        "nav.tools": "#navbarToolsDropdown",
        "nav.view": "#navbarViewDropdown",
        "nav.help": "#navbarHelpDropdown",
        "nav.settings": "#nav_settings",
        "export.image": "#nav_export_menu",
        "import.menu": "#sample-import-menu",
        "import.home": "#sample-import-home",
        "import.project": "#nav_import_project",
        "export.project": "#nav_export_project",
        "dataset.nav": ".dataset-nav",
        "depth.strip": "#viewer_depth_strip",
        "time.strip": "#viewer_timeline",
        "status.chip": "#app_status",
        "remote.globe": "#remote_globe",
        "ai.button": "#plexora_ai_button",
        "home.card": "#quick_view_card",
        "home.browse": "#quick_view_go",
        "home.folder": '#quick_view_kind [data-kind="directory"]',
        // The project the tour was on, on the Samples page (or the first one there).
        "samples.project": () => {
            const last = quiet(() => JSON.parse(global.sessionStorage.getItem(LAST_PROJECT_KEY)), null);
            const name = last && last.name;
            const mine = name ? doc().querySelector(`[data-project-name="${quiet(() => global.CSS.escape(name), name)}"] a`) : null;
            return mine || doc().querySelector("[data-project-name] a");
        },
        // The sample's file in the open file browser (explorerListing.js sets data-name on each row).
        "explorer.sample": () => {
            const name = (sampleState.file || (sampleInfo() || {}).file || "exemplar-001.plexora");
            return doc().querySelector(`dialog[open] [data-name="${quiet(() => global.CSS.escape(name), name)}"]`);
        },
        "explorer.open": "dialog[open] .plx-explorer-primary",
        "nav.tools-menu": '#topBar .dropdown-menu[aria-labelledby="navbarToolsDropdown"]',
        "cells.none": '#cell_display_control [data-cell-mode="none"]',
        "home.path": "#quick_view_path_input",
        "home.where": "#quick_view_where",
        "home.recent": ".quick-view-recent-open",
        "samples.import": "#sample-import",
        "samples.bundle": "#project-bundle-import",
        "samples.dataset": "#dataset-create",
        "samples.card": ".project-card",
        "settings.data": '#settings_rail [data-section="data"]',
        "settings.remotes": '#settings_rail [data-section="remotes"]',
        "settings.nodes": '#settings_rail [data-section="nodes"]',
        "settings.tutorials": '#settings_rail [data-section="tutorials"]',
        "settings.account": '#settings_rail [data-section="license"]',
        // Another product's licence card (a plugin draws it in #settings_license_products), and its file
        // button (hidden once that product is licensed: then the card).
        "settings.products": () => Array.from(doc().querySelectorAll("#settings_license_products .license-product"))
            .find(shown) || null,
        "settings.product-file": () => Array.from(doc().querySelectorAll("#settings_license_products .license-product .license-product-file"))
            .find(shown) || Array.from(doc().querySelectorAll("#settings_license_products .license-product")).find(shown) || null,
    };

    // -- core's facts ---------------------------------------------------------------

    let moved = false;
    let watchingViewport = false;

    /** `plexora:viewport-moved` when the user moves the image -- a viewport change within a moment of
     *  their own wheel, press or key on the canvas, so the viewer settling on its home view, a fit or an
     *  agent's move is not mistaken for it. At most one every 300 ms. */
    function watchViewport() {
        if (watchingViewport) return;
        const viewer = quiet(() => global.__plexora.seaDragonViewer, null);
        const canvas = doc().getElementById("openseadragon_wrapper");
        if (!viewer || typeof viewer.onViewportChange !== "function" || !canvas) return;
        watchingViewport = true;
        let touched = 0;
        let sent = 0;
        const touch = () => { touched = Date.now(); };
        for (const name of ["wheel", "pointerdown", "dblclick", "keydown"]) {
            canvas.addEventListener(name, touch, { capture: true, passive: true });
        }
        viewer.onViewportChange(() => {
            const now = Date.now();
            if (now - touched > 1500 || now - sent < 300) return;
            sent = now;
            moved = true;
            global.dispatchEvent(new global.CustomEvent("plexora:viewport-moved"));
        });
    }

    function registerCoreFacts() {
        facts.set("viewer.open", () => onViewer());
        facts.set("viewer.moved", () => moved);
        facts.set("cells.shown", () => {
            const mode = quiet(() => global.__plexora.viewerControls.mode, null);
            return Boolean(mode && mode !== "none");
        });
        facts.set("bookmarks.any", () => quiet(() => doc().querySelectorAll(".plx-bookmark-item").length > 0, false));
        facts.set("sidebar.open", () => !quiet(() => doc().getElementById("bodyDiv").classList.contains("sidebar-collapsed"), false));
    }

    // -- the view as it was ----------------------------------------------------------

    function snapshotView() {
        const sidebar = quiet(() => global.__plexora.viewerSidebar, null);
        if (!sidebar || typeof sidebar.snapshotSlots !== "function") return null;
        return {
            ds: datasource(),
            slots: quiet(() => sidebar.snapshotSlots(), null),
            cellMode: quiet(() => global.__plexora.viewerControls.mode, null),
        };
    }

    function rememberView() {
        if (!onViewer()) return;
        const snap = snapshotView();
        if (!snap || !Array.isArray(snap.slots)) return;
        try { global.sessionStorage.setItem(SNAPSHOT_KEY, JSON.stringify(snap)); } catch (error) { /* none */ }
    }

    function savedView() {
        const snap = quiet(() => JSON.parse(global.sessionStorage.getItem(SNAPSHOT_KEY)), null);
        return snap && snap.ds === datasource() && Array.isArray(snap.slots) ? snap : null;
    }

    function viewChanged(snap) {
        const now = snapshotView();
        if (!snap || !now || !Array.isArray(now.slots)) return false;
        const key = (slots) => JSON.stringify(slots.map((s) => [s.name, s.colorHex, Boolean(s.enabled),
            Array.isArray(s.range) ? s.range.map((v) => Math.round(Number(v) * 1000)) : null]));
        return key(snap.slots) !== key(now.slots) || (snap.cellMode && snap.cellMode !== now.cellMode);
    }

    /** Put the channels and the cell display back as they were when the tutorial started, and save that:
     *  it is the user's own arrangement. */
    async function restoreView(snap) {
        const sidebar = quiet(() => global.__plexora.viewerSidebar, null);
        if (!snap || !sidebar) return false;
        await sidebar.applyLaunchChannels(snap.slots.map((slot) => {
            const row = { name: slot.name, color: slot.colorHex, enabled: Boolean(slot.enabled) };
            if (Array.isArray(slot.range)) row.range = [slot.range[0], slot.range[1]];
            row.curve = slot.curve || null;
            if (slot.source) row.source = slot.source;
            return row;
        }), { silent: true });
        if (typeof sidebar.scheduleSaveChannels === "function") sidebar.scheduleSaveChannels();
        const controls = quiet(() => global.__plexora.viewerControls, null);
        if (snap.cellMode && controls && controls.mode !== snap.cellMode && controls.selectMode) {
            await controls.selectMode(snap.cellMode);
        }
        return true;
    }

    // -- the end card --------------------------------------------------------------

    function el(tag, className, text) {
        const node = doc().createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = String(text);
        return node;
    }

    function closeEnd() {
        if (endCard) {
            endCard.remove();
            // The remembered view belonged to the tutorial that just ended.
            try { global.sessionStorage.removeItem(SNAPSHOT_KEY); } catch (error) { /* none */ }
        }
        endCard = null;
    }

    async function showEnd(finished) {
        closeEnd();
        const resolved = current && current.guide;
        if (!resolved) return;
        const snap = savedView();
        const changed = snap && viewChanged(snap);
        let related = [];
        if (finished) {
            try {
                const all = await catalog({ fresh: true });
                const byId = new Map((all.tutorials || []).map((t) => [t.id, t]));
                related = (resolved.related || []).map((id) => byId.get(id))
                    .filter((t) => t && t.available && t.status !== "done").slice(0, 3);
            } catch (error) {
                related = [];
            }
        }
        if (!finished && !changed) return;
        const card = el("section", "plx-guide-card plx-tutorial-end");
        card.setAttribute("role", "region");
        card.setAttribute("aria-label", "Tutorial finished");
        const head = el("header", "plx-guide-head");
        const headText = el("div", "plx-guide-head-text");
        headText.appendChild(el("div", "plx-guide-kicker", finished ? "Tutorial complete" : "Tutorial closed"));
        const close = el("button", "plx-guide-icon", "×");
        close.type = "button";
        close.setAttribute("aria-label", "Close");
        close.addEventListener("click", closeEnd);
        const brandRow = el("div", "plx-guide-brand-row");
        brandRow.append(brandMark(), el("span", "plx-guide-spacer"), close);
        head.append(brandRow, headText);
        const body = el("div", "plx-guide-body");
        const title = el("h3", "plx-guide-title");
        if (finished) {
            const tick = el("span", "plx-guide-tick", "✓");
            title.appendChild(tick);
        }
        title.appendChild(doc().createTextNode(resolved.title));
        body.appendChild(title);
        if (finished) {
            body.appendChild(el("p", "plx-tutorial-end-text",
                "Find it again under Help > Guided Tutorials."));
        }
        if (changed) {
            const row = el("div", "plx-guide-notice is-info");
            row.appendChild(el("span", "plx-guide-notice-text",
                "Your view changed during the tutorial."));
            const back = el("button", "plx-guide-btn plx-guide-notice-action", "Put my view back");
            back.type = "button";
            back.addEventListener("click", async () => {
                back.disabled = true;
                const ok = await restoreView(snap).catch(() => false);
                back.textContent = ok ? "Put back" : "Could not put it back";
            });
            row.appendChild(back);
            body.appendChild(row);
        }
        if (related.length) {
            body.appendChild(el("div", "plx-guide-label", "Try next"));
            const list = el("div", "plx-tutorial-related");
            for (const item of related) {
                const button = el("button", "plx-tutorial-related-item");
                button.type = "button";
                const icon = el("span", `plx-tutorial-related-icon fas fa-${item.icon || "compass"}`);
                icon.setAttribute("aria-hidden", "true");
                const words = el("span", "plx-tutorial-related-words");
                words.append(el("span", "plx-tutorial-related-title", item.title),
                             el("span", "plx-tutorial-related-summary", item.summary));
                button.append(icon, words);
                button.addEventListener("click", () => { closeEnd(); start(item.id); });
                list.appendChild(button);
            }
            body.appendChild(list);
        }
        const foot = el("footer", "plx-guide-foot");
        const all = el("button", "plx-guide-btn", "All tutorials");
        all.type = "button";
        all.addEventListener("click", () => { closeEnd(); browse(); });
        const done = el("button", "plx-guide-btn is-primary", "Close");
        done.type = "button";
        done.addEventListener("click", closeEnd);
        foot.append(all, el("span", "plx-guide-spacer"), done);
        card.append(head, body, foot);
        card.addEventListener("keydown", (event) => {
            event.stopPropagation();
            if (event.key === "Escape") closeEnd();
        });
        const layer = el("div", "plx-guide-layer plx-tutorial-end-layer");
        layer.appendChild(card);
        doc().body.appendChild(layer);
        endCard = layer;
        global.requestAnimationFrame(() => card.classList.add("is-in"));
        if (!finished) global.setTimeout(() => { if (endCard === layer) closeEnd(); }, 12000);
    }

    // -- starting ------------------------------------------------------------------

    // -- a tool tutorial's about card ------------------------------------------------------

    let aboutLoading = null;

    function loadAbout() {
        if (global.PlexoraTutorialAbout) return Promise.resolve(global.PlexoraTutorialAbout);
        if (aboutLoading) return aboutLoading;
        const own = Array.from(doc().scripts).find((s) => /services\/tutorials\.js/.test(s.src));
        const src = own ? own.src.replace("services/tutorials.js", "views/tutorialAbout.js")
            : url("client/src/js/views/tutorialAbout.js");
        aboutLoading = new Promise((resolve, reject) => {
            const script = doc().createElement("script");
            script.src = src;
            script.onload = () => resolve(global.PlexoraTutorialAbout);
            script.onerror = () => { aboutLoading = null; reject(new Error("the about card did not load")); };
            doc().head.appendChild(script);
        });
        return aboutLoading;
    }

    /** The tutorial's card, when it has an about or a video: "start", "later", "never", "guides", or null
     *  (no card). `opts.play` starts its video at once; `opts.part` ({title, purpose, notes, start, tour}) is
     *  one tool's part of it, in that tool's own words (openPart). */
    async function askAbout(id, offerIt, opts = {}) {
        let resolved = null;
        try {
            resolved = (await request("GET", withDs(`tutorials/${encodeURIComponent(id)}`))).guide;
        } catch (error) {
            return null;
        }
        if (!resolved || (!resolved.about && !resolved.video)) return null;
        const own = opts.part || null;
        const item = own ? null : await catalogItem(id).catch(() => null);
        try {
            const about = await loadAbout();
            return await about.show({
                title: (own && own.title) || resolved.title, summary: resolved.summary,
                about: own && own.purpose ? { purpose: own.purpose, notes: own.notes || [] } : resolved.about || null,
                video: resolved.video ? { ...resolved.video, start: own ? own.start : resolved.video.start } : null,
                thumbnail: resolved.video ? url(`tutorials/${encodeURIComponent(id)}/thumbnail`) : "",
                minutes: item && item.minutes, offer: offerIt, play: Boolean(opts.play),
                tour: own ? own.tour : resolved.tour !== false,
            });
        } catch (error) {
            console.error("tutorials: the about card", error);
            return null;
        }
    }

    async function start(id, opts = {}) {
        if (!guide) return false;
        closeEnd();
        closeDiscover();
        const item = await catalogItem(id);
        // A video with no tour yet: its card is all there is.
        if (item && item.tour === false) {
            if ((await askAbout(id, false)) === "guides") browse();
            return false;
        }
        // A tool's tutorial opens with its card (video, what the tool is for) -- the first time, and
        // whenever the user asks for it by its compass (`ask`), not on a plain resume.
        if (!opts.at && !opts.skipAbout) {
            if (opts.ask || !item || item.status !== "active") {
                const answer = await askAbout(id, false);
                if (answer === "guides") { browse(); return false; }
                if (answer && answer !== "start") return false;
            }
        }
        // What asked for the guide steps aside for the tour (the import dialog covers the home page).
        if (typeof opts.beforeStart === "function") quiet(() => opts.beforeStart());
        rememberView();
        const ok = await guide.start(PROVIDER, REF, id, opts.at ? { at: opts.at } : {});
        if (ok) {
            afterChange();
            const row = doc().getElementById("home_tutorial");
            if (row && id === FIRST_RUN) row.remove();
        }
        return ok;
    }

    async function offer(id) {
        if (!guide || guide.session() || dialogOpen()) return false;
        let item = null;
        try {
            item = await catalogItem(id);
            if (!item || !item.available || item.never || item.offered || item.status) return false;
        } catch (error) {
            return false;
        }
        if (guide.session() || dialogOpen()) return false;
        // A tutorial with an about card offers itself with that card: what the tool is for, then
        // Show me how, Not now or Don't show again.
        const markOffered = () => {
            request("PUT", "tutorials", { ops: [{ op: "offered", guide: id }] }).catch(() => {});
            const local = fv();
            local.offered = [...(local.offered || []), id];
            try { global.sessionStorage.setItem(OFFERED_KEY, "1"); } catch (error) { /* none */ }
        };
        const answer = await askAbout(id, true);
        if (answer) {
            markOffered();
            if (answer === "start") return start(id, { skipAbout: true });
            if (answer === "never") {
                request("PUT", "tutorials", { ops: [{ op: "never", guide: id }] }).catch(() => {});
                const local = fv();
                local.never = [...(local.never || []), id];
            }
            catalogCache = null;
            return true;
        }
        // A video with no tour has no small offer card to fall back to.
        if (item.tour === false || guide.session() || dialogOpen()) return false;
        const ok = await guide.offer(PROVIDER, REF, id);
        if (ok) {
            // Shown is offered: it is never offered again, whatever the answer.
            request("PUT", "tutorials", { ops: [{ op: "offered", guide: id }] }).catch(() => {});
            const local = fv();
            local.offered = [...(local.offered || []), id];
            try { global.sessionStorage.setItem(OFFERED_KEY, "1"); } catch (error) { /* none */ }
        }
        return ok;
    }

    function mayOffer(id) {
        const t = fv();
        if (!id || t.auto === false || t.active) return false;
        // Offers are for a newcomer only, and only of the tutorials Plexora had when they started: one an
        // update adds waits in Help.
        if (t.existing !== false || !(t.offers || []).includes(id)) return false;
        if ((t.offered || []).includes(id) || (t.never || []).includes(id) || (t.started || []).includes(id)) return false;
        // One offer per page: a second waits for the next visit.
        if (quiet(() => global.sessionStorage.getItem(OFFERED_KEY), null) === "1") return false;
        return true;
    }

    function offerSoon(id) {
        if (!mayOffer(id)) return;
        if (offerTimer !== null) global.clearTimeout(offerTimer);
        offerTimer = global.setTimeout(() => {
            offerTimer = null;
            if (mayOffer(id)) offer(id);
        }, OFFER_DELAY_MS);
    }

    function index() {
        return fv().index || { tools: {}, pages: {} };
    }

    function pageOffers() {
        try { global.sessionStorage.removeItem(OFFERED_KEY); } catch (error) { /* none */ }
        if (startAfterSample()) return;
        if (onViewer()) {
            const ds = datasource();
            if (ds) {
                try {
                    global.sessionStorage.setItem(LAST_PROJECT_KEY,
                        JSON.stringify({ name: ds, href: global.location.pathname + global.location.search }));
                } catch (error) { /* none */ }
            }
            if (fv().existing !== false) return;
            viewerReady().then(() => offerSoon(FIRST_RUN));
            return;
        }
        for (const [page, id] of Object.entries(index().pages || {})) {
            const host = page.includes(".") ? null : page;
            if (host && host !== "viewer" && hostActive(host)) offerSoon(id);
        }
    }

    function hostActive(host) {
        return { home: onPage("quick_view_card"), samples: onPage("dataset-create"),
                 settings: onPage("settings_rail") }[host]?.() || false;
    }

    // -- the sample project ------------------------------------------------------------

    const AFTER_SAMPLE_KEY = "plexora:tutorial-after-sample";
    const LAST_PROJECT_KEY = "plexora:tutorial-last-project";

    /** Whether a project's viewer page is there (a deleted project's address answers 404). */
    async function projectExists(href) {
        try {
            const answer = await global.fetch(href, { method: "HEAD", credentials: "same-origin" });
            return answer.ok;
        } catch (error) {
            return true;      // offline or refused: let the page itself say
        }
    }
    let sampleCard = null;
    //: The sample's folder and file here, once asked (`prefetchSample`).
    const sampleState = { folder: "", file: "", local: "", fetching: null };
    let browsePressedAt = 0;

    /** Fetch the sample's file into its folder on this computer, without importing it. */
    function prefetchSample() {
        if (onWebsite() || !sampleInfo()) return Promise.resolve(null);
        if (sampleState.fetching) return sampleState.fetching;
        sampleState.fetching = (async () => {
            const known = sampleInfo();
            const status = await request("GET", "samples/v1/status");
            const info = (status.samples || []).find((x) => x.id === known.id) || {};
            sampleState.folder = status.folder || "";
            sampleState.file = info.file || "";
            sampleState.local = info.local || "";
            if (!sampleState.local) {
                let job = (await request("POST", "samples/v1/install", { sample: known.id, fetch_only: true })).job;
                while (job && (job.state === "downloading" || job.state === "unpacking")) {
                    await wait(500);
                    job = (await request("GET", "samples/v1/status")).job;
                }
                if (job && job.state === "fetched") sampleState.local = job.path || "";
            }
            return sampleState.local || null;
        })().catch((error) => {
            console.error("tutorials: the sample could not be fetched", error);
            return null;
        }).finally(() => {
            // Asked again next time: the folder may have been deleted (then it is downloaded again).
            sampleState.fetching = null;
        });
        return sampleState.fetching;
    }

    /** Where Browse opens while a tutorial runs: inside the example folder, its four files in view. */
    function browseStart() {
        const s = guide && guide.session();
        return s && s.provider === PROVIDER ? sampleState.local || sampleState.folder || "" : "";
    }

    /** The sample's file picked on the home page during a tutorial: opened as the sample, not imported
     *  as a copy, and the tutorial carries on in its viewer. */
    function onBundlePicked(event) {
        const path = String((event && event.detail && event.detail.path) || "");
        const s = guide && guide.session();
        const name = sampleState.file || (sampleInfo() || {}).file;
        if (!s || s.provider !== PROVIDER || !name || !path.endsWith(name)) return;
        event.preventDefault();
        sample.open({});
    }

    function sampleInfo() {
        return fv().sample || null;
    }

    function onWebsite() {
        return Boolean(global.PlexoraBackend && global.PlexoraBackend.kind === "browser");
    }

    function megabytes(n) {
        return `${Math.max(1, Math.round((Number(n) || 0) / 1e6))} MB`;
    }

    function closeSampleCard() {
        if (sampleCard) sampleCard.remove();
        sampleCard = null;
    }

    /** A small card with the download's progress and Cancel, bottom right. */
    function sampleProgress(onCancel) {
        closeSampleCard();
        const card = el("section", "plx-guide-card plx-tutorial-end plx-tutorial-sample");
        card.setAttribute("role", "status");
        const body = el("div", "plx-guide-body");
        body.appendChild(brandMark());
        body.appendChild(el("div", "plx-guide-kicker", "Example image"));
        const title = el("h3", "plx-guide-title", "Opening the example image");
        const line = el("p", "plx-tutorial-end-text", "Starting…");
        const bar = el("div", "plx-tutorials-progress");
        const fill = el("span", "plx-tutorials-progress-fill");
        bar.appendChild(fill);
        body.append(title, bar, line);
        const foot = el("footer", "plx-guide-foot");
        const stop = el("button", "plx-guide-btn", "Cancel");
        stop.type = "button";
        stop.addEventListener("click", () => { onCancel(); closeSampleCard(); });
        foot.append(el("span", "plx-guide-spacer"), stop);
        card.append(body, foot);
        const layer = el("div", "plx-guide-layer plx-tutorial-end-layer");
        layer.appendChild(card);
        doc().body.appendChild(layer);
        sampleCard = layer;
        global.requestAnimationFrame(() => card.classList.add("is-in"));
        return {
            set(done, total, words) {
                const share = total ? Math.min(1, done / total) : 0;
                fill.style.width = `${Math.round(share * 100)}%`;
                line.textContent = words || `${megabytes(done)} of ${megabytes(total)}`;
            },
            fail(text) {
                title.textContent = "The example could not be opened";
                line.textContent = text;
                stop.textContent = "Close";
            },
        };
    }

    function afterSample(then) {
        try {
            if (then) global.sessionStorage.setItem(AFTER_SAMPLE_KEY, then);
        } catch (error) { /* none */ }
    }

    async function sha256Hex(buffer) {
        const digest = await global.crypto.subtle.digest("SHA-256", buffer);
        return Array.from(new Uint8Array(digest)).map((b) => b.toString(16).padStart(2, "0")).join("");
    }

    /** The website: the page fetches the file itself, checks it, and hands it to the import dialog. */
    async function openSampleOnWebsite(info, then) {
        const controller = new AbortController();
        const ui = sampleProgress(() => controller.abort());
        try {
            const response = await global.fetch(info.url, { signal: controller.signal, credentials: "omit" });
            if (!response.ok || !response.body) throw new Error(`the server answered ${response.status}`);
            const reader = response.body.getReader();
            const parts = [];
            let done = 0;
            for (;;) {
                const { done: end, value } = await reader.read();
                if (end) break;
                parts.push(value);
                done += value.byteLength;
                ui.set(done, info.bytes);
            }
            ui.set(done, info.bytes, "Checking the file…");
            const blob = new Blob(parts, { type: "application/zip" });
            if (blob.size !== info.bytes || await sha256Hex(await blob.arrayBuffer()) !== info.sha256) {
                throw new Error("the file did not match its checksum");
            }
            closeSampleCard();
            afterSample(then);
            const file = new File([blob], info.file || "sample.plexora", { type: "application/zip" });
            if (global.PlexoraProjectImport) global.PlexoraProjectImport.open({ file });
        } catch (error) {
            if (error && error.name === "AbortError") return;
            ui.fail(error && error.message ? `${error.message}. Nothing was imported.` : "Nothing was imported.");
        }
    }

    /** This computer: the server downloads, checks and imports it; the page follows the job. */
    async function openSampleHere(info, then, fresh) {
        let stopped = false;
        const ui = sampleProgress(() => {
            stopped = true;
            request("POST", "samples/v1/install/cancel", {}).catch(() => {});
        });
        try {
            let job = (await request("POST", "samples/v1/install", { sample: info.id, fresh: Boolean(fresh) })).job;
            while (!stopped && job && ["downloading", "unpacking", "importing"].includes(job.state)) {
                ui.set(job.done || 0, job.total || info.folder_bytes || info.bytes,
                       job.state === "importing" ? "Adding it to your projects…"
                           : job.state === "unpacking" ? "Unpacking…" : null);
                await wait(400);
                job = (await request("GET", "samples/v1/status")).job;
            }
            if (stopped) return false;
            if (!job || job.state !== "done" || !job.project) {
                ui.fail((job && job.error) || "The download did not finish.");
                return false;
            }
            ui.set(1, 1, "Opening…");
            afterSample(then);
            if (guide) guide.flush();
            global.location.href = url(encodeURIComponent(job.project));
            return true;
        } catch (error) {
            ui.fail(error && error.message ? error.message : "The download did not finish.");
            return false;
        }
    }

    const sample = {
        available: () => Boolean(sampleInfo()),
        info: sampleInfo,
        /** Open the sample image, downloading it the first time; `then`: a tutorial to start on it. */
        async open(opts = {}) {
            const known = sampleInfo();
            if (!known) return false;
            closeEnd();
            // Its size, address and checksum, from the server that pins them.
            let info = null;
            try {
                info = ((await request("GET", "samples/v1/status")).samples || []).find((s) => s.id === known.id);
            } catch (error) {
                info = null;
            }
            if (!info) return false;
            if (info.project && !opts.fresh) {
                afterSample(opts.then);
                if (guide) guide.flush();
                global.location.href = url(encodeURIComponent(info.project));
                return true;
            }
            return onWebsite() ? openSampleOnWebsite(info, opts.then) : openSampleHere(info, opts.then, opts.fresh);
        },
    };

    /** A tutorial asked for before the sample was opened starts once its viewer is up. */
    function startAfterSample() {
        let then = null;
        try {
            then = global.sessionStorage.getItem(AFTER_SAMPLE_KEY);
            if (then && onViewer()) global.sessionStorage.removeItem(AFTER_SAMPLE_KEY);
        } catch (error) {
            then = null;
        }
        if (!then || !onViewer()) return false;
        viewerReady().then(() => global.setTimeout(() => start(then), 600));
        return true;
    }

    // -- entry points ----------------------------------------------------------------

    let browserLoading = null;

    function loadBrowser() {
        if (global.PlexoraTutorialBrowser) return Promise.resolve(global.PlexoraTutorialBrowser);
        if (browserLoading) return browserLoading;
        const own = Array.from(doc().scripts).find((s) => /services\/tutorials\.js/.test(s.src));
        const src = own ? own.src.replace("services/tutorials.js", "views/tutorialBrowser.js")
            : url("client/src/js/views/tutorialBrowser.js");
        browserLoading = new Promise((resolve, reject) => {
            const script = doc().createElement("script");
            script.src = src;
            script.onload = () => resolve(global.PlexoraTutorialBrowser);
            script.onerror = () => { browserLoading = null; reject(new Error("the tutorials browser did not load")); };
            doc().head.appendChild(script);
        });
        return browserLoading;
    }

    /** A compass: the tour if it is running for this guide, else the guide's card. */
    function openGuide(id, opts = {}) {
        const s = guide && guide.session();
        if (s && s.provider === PROVIDER && s.guide === id) return guide.show();
        return start(id, { ask: true, beforeStart: opts.beforeStart });
    }

    /** Watch: the guide's card with its video playing; Show me how from there starts the tour. */
    async function watch(id) {
        if (!guide) return false;
        closeEnd();
        closeDiscover();
        const answer = await askAbout(id, false, { play: true });
        if (answer === "start") return start(id, { skipAbout: true });
        if (answer === "guides") browse();
        return false;
    }

    /** Which video covers `<owner>.<name>`, and where it starts: `{id, start}`, or null (server page_index). */
    function part(name) {
        const parts = index().parts || {};
        return Object.prototype.hasOwnProperty.call(parts, name) ? parts[name] : null;
    }

    /** A tool's compass when its video covers other tools too: the card at this tool's part. `title`, `purpose`
     *  and `notes` are the tool's own; with `onStart`, Show me how calls it. */
    async function openPart(name, opts = {}) {
        const found = part(name);
        if (!found) return false;
        closeEnd();
        closeDiscover();
        const canStart = typeof opts.onStart === "function";
        const answer = await askAbout(found.id, false, { part: { title: opts.title, purpose: opts.purpose,
            notes: opts.notes, start: found.start, tour: canStart } });
        if (answer === "guides") browse();
        if (answer === "start" && canStart) opts.onStart();
        return Boolean(answer);
    }

    async function browse(opts = {}) {
        closeDiscover();
        const browser = await loadBrowser();
        return browser.open({ ...opts, api: publicApi });
    }

    /** A compact button that starts (or resumes) one tutorial, with how far along it is. */
    function entry(mount, id, opts = {}) {
        if (!mount || !id) return null;
        const button = el("button", `${opts.className || "plx-tutorial-entry"} plx-guide-icon`);
        button.type = "button";
        const label = opts.label || "Guided tutorial";
        button.setAttribute("aria-label", label);
        button.setAttribute("data-tooltip", label);
        button.dataset.guide = "tutorials.entry";
        const icon = el("span", "fas fa-compass");
        icon.setAttribute("aria-hidden", "true");
        button.appendChild(icon);
        button.addEventListener("click", (event) => {
            event.stopPropagation();
            openGuide(id);
        });
        mount.appendChild(button);
        return button;
    }

    /** The compass on a tool card's header, beside its `?`, for a tool that has a tutorial. */
    function toolEntry(name) {
        const id = (index().tools || {})[name];
        if (!id) return;
        const card = doc().querySelector(`[data-tool-card="${quiet(() => global.CSS.escape(name), name)}"]`);
        const header = card && card.querySelector(".tool-card-header");
        if (!header || header.querySelector(".tool-card-tutorial")) return;
        let slot = header.querySelector(".tool-card-extras");
        if (!slot) {
            // The slot toolLoader makes for the `?`, made the same way for a tool with no help text.
            slot = el("div", "tool-card-extras");
            header.insertBefore(slot, header.querySelector(".tool-card-eye") || header.querySelector(".tool-card-remove"));
        }
        const help = slot.querySelector(".tool-card-help");
        const button = entry(slot, id, { className: "tool-card-tutorial", label: "Guided tutorial" });
        if (button && help) slot.insertBefore(button, help);
    }

    // -- the tour's last step: a tool picked from the Tools menu -------------------------

    //: When the first-run tour ended because the user picked a tool from the menu it pointed at.
    let toolPickedAt = 0;
    const TOOL_PICK_MS = 6000;

    /** The tour's last step points at the open Tools menu and says each tool offers a tutorial: a
     *  tool picked there ends the tour (no list of tutorials over the tool), and that tool's own
     *  tutorial starts when it opens (onToolShown). */
    function onToolsMenuPick(event) {
        const s = guide && guide.session();
        if (!s || s.provider !== PROVIDER || s.guide !== FIRST_RUN || !/\/tools$/.test(s.step || "")) return;
        const menu = doc().querySelector(CORE_ANCHORS["nav.tools-menu"]);
        const item = event.target && event.target.closest ? event.target.closest("a, button, [role='menuitem']") : null;
        if (!menu || !item || !menu.contains(item)) return;
        toolPickedAt = Date.now();
        guide.next();
    }

    function toolJustPicked() {
        return toolPickedAt && Date.now() - toolPickedAt < TOOL_PICK_MS;
    }

    // -- a tool's first questions ---------------------------------------------------------

    /** The first time a tool asks about the data (which columns are markers, the cell id, ...), a short
     *  walk through that form: once, with automatic offers on, and never over another tutorial. */
    function onRequirementsShown() {
        const t = fv();
        if (!guide || t.auto === false || guide.session()) return;
        if (t.existing !== false || !(t.offers || []).includes(TOOL_SETUP)) return;
        if ((t.started || []).includes(TOOL_SETUP) || (t.never || []).includes(TOOL_SETUP)) return;
        t.started = [...(t.started || []), TOOL_SETUP];
        global.setTimeout(() => start(TOOL_SETUP, { skipAbout: true }), 250);
    }

    /** The form closed without an answer: the walk through it ends too. */
    function onRequirementsClosed(event) {
        const s = guide && guide.session();
        if (!s || s.guide !== TOOL_SETUP || s.provider !== PROVIDER) return;
        if (!(event && event.detail && event.detail.saved)) guide.exit();
    }

    function onToolShown(event) {
        const name = event && event.detail && event.detail.name;
        if (!name) return;
        toolEntry(name);
        const id = (index().tools || {})[name];
        if (id && toolJustPicked() && !(guide && guide.session())) {
            // Picked from the tour's last step: its tutorial now, not an offer of it.
            toolPickedAt = 0;
            global.setTimeout(() => start(id), 400);
            pushSoon();
            return;
        }
        if (id) offerSoon(id);
        // A tutorial waiting for this tool to open moves on.
        pushSoon();
    }

    // -- discovery prompts ------------------------------------------------------------

    function closeDiscover() {
        if (discoverCard) discoverCard.remove();
        discoverCard = null;
    }

    /** A one-time, dismissible note pointing at something new. One per page, never during a tutorial. */
    function discover(spec) {
        // A "new here" note is news to a newcomer only: someone returning after an update is not stopped.
        if (!spec || !spec.id || discoverCard || fv().auto === false || fv().existing !== false) return false;
        if ((fv().seen || []).includes(spec.id) || (guide && guide.session())) return false;
        const target = typeof spec.target === "string" ? doc().querySelector(spec.target) : spec.target;
        if (!shown(target)) return false;
        const seen = () => {
            request("PUT", "tutorials", { ops: [{ op: "seen", id: spec.id }] }).catch(() => {});
            const local = fv();
            local.seen = [...(local.seen || []), spec.id];
        };
        const card = el("section", "plx-guide-card plx-tutorial-discover");
        card.setAttribute("role", "region");
        card.setAttribute("aria-label", spec.title || "New");
        const body = el("div", "plx-guide-body");
        body.appendChild(brandMark());
        body.appendChild(el("div", "plx-guide-kicker", "New"));
        body.appendChild(el("h3", "plx-guide-title", spec.title || ""));
        if (spec.text) body.appendChild(el("p", "plx-tutorial-end-text", spec.text));
        const foot = el("footer", "plx-guide-foot");
        const dismiss = el("button", "plx-guide-btn", "Dismiss");
        dismiss.type = "button";
        dismiss.addEventListener("click", () => { seen(); closeDiscover(); });
        foot.append(el("span", "plx-guide-spacer"), dismiss);
        if (spec.action) {
            const go = el("button", "plx-guide-btn is-primary", spec.action.label);
            go.type = "button";
            go.addEventListener("click", () => { seen(); closeDiscover(); spec.action.run(); });
            foot.appendChild(go);
        }
        card.append(body, foot);
        const layer = el("div", "plx-guide-layer plx-tutorial-discover-layer");
        layer.appendChild(card);
        doc().body.appendChild(layer);
        const rect = target.getBoundingClientRect();
        const width = 300;
        const left = Math.max(8, Math.min(rect.left, global.innerWidth - width - 8));
        card.style.left = `${Math.round(left)}px`;
        card.style.top = `${Math.round(rect.bottom + 10)}px`;
        discoverCard = layer;
        global.requestAnimationFrame(() => card.classList.add("is-in"));
        return true;
    }

    // -- wiring ----------------------------------------------------------------------

    function afterChange() {
        watchViewport();
        // A tutorial that began on another page (the home page) remembers the view the first time it is
        // on this project's viewer, so its last card can offer to put it back.
        const s = guide && guide.session();
        if (s && s.provider === PROVIDER && onViewer() && !savedView()
            && quiet(() => global.__plexora.viewerSidebar.channelSlots.length, 0)) rememberView();
        rebridge();
        repoll();
        pushSoon();
    }

    /** The viewer built (main.js's `__plexoraReady`), or the page loaded on a page with no viewer. This
     *  script can run before main.js has made the promise, so it waits for it to appear. */
    function viewerReady() {
        return new Promise((resolve) => {
            const check = () => {
                if (global.__plexoraReady) Promise.resolve(global.__plexoraReady).then(resolve, resolve);
                else if (doc().readyState === "complete") resolve();
                else global.setTimeout(check, 100);
            };
            check();
        });
    }

    /** A finished tour leaves the viewer as a place to explore: menus it opened closed, the whole image
     *  in view. */
    function settleViewer() {
        closeMenusBut([]);
        if (onViewer()) quiet(() => global.__plexora.seaDragonViewer.viewer.viewport.goHome(false), null);
    }

    function register(api) {
        guide = api;
        guide.provider(PROVIDER, provider);
        registerHosts();
        registerCoreFacts();
        guide.on("step", afterChange);
        guide.on("show", afterChange);
        guide.on("change", () => { rebridge(); repoll(); });
        guide.on("hide", () => { unbridge(); repoll(); });
        guide.on("exit", (detail) => {
            unbridge();
            repoll();
            if (!detail || detail.provider !== PROVIDER) return;
            catalogCache = null;
            const local = fv();
            local.active = null;
            const quietEnd = current && current.guide && current.guide.id === detail.guide && current.guide.end === "quiet";
            if (detail.finished && (toolJustPicked() || quietEnd)) {
                // Ended by picking a tool, or a helper that hands on (the tool's questions): nothing over
                // what comes next.
            } else if (detail.finished) {
                // The viewer left to explore, and what to learn next in the middle of it.
                settleViewer();
                const title = current && current.guide && current.guide.id === detail.guide ? current.guide.title : "";
                browse({ finished: title || "the tutorial" });
            } else if (!detail.declined) {
                showEnd(false);
            }
            if (detail.declined === "never") local.never = [...(local.never || []), detail.guide];
        });
        guide.on("browse", () => browse());
        // A tutorial left running on another page carries on here.
        guide.resume().then((ok) => {
            if (ok) afterChange();
            // A tour running on the home page: its example file ready for Browse.
            if (ok && hostActive("home")) prefetchSample();
        });
        // Every event any step may wait for also asks the facts again.
        for (const name of ["plexora:cell-mode-changed", "plexora:bookmarks-changed", "plexora:tool-shown",
            "plexora:tool-hidden", "plexora:viewport-moved", "plexora:layer-ready"]) {
            global.addEventListener(name, pushSoon);
        }
        global.addEventListener("plexora:tool-shown", onToolShown);
        doc().addEventListener("click", onToolsMenuPick, true);
        global.addEventListener("plexora:requirements-shown", onRequirementsShown);
        global.addEventListener("plexora:requirements-closed", onRequirementsClosed);
        global.addEventListener("plexora:bundle-picked", onBundlePicked);
        // The router swaps the viewer and the home page without a load: a tutorial on one of them
        // finds its page again.
        for (const name of ["plexora:viewer-shown", "plexora:viewer-hidden"]) {
            global.addEventListener(name, () => global.setTimeout(() => {
                closeMenusBut([]);
                if (guide && typeof guide.relayout === "function") guide.relayout();
                afterChange();
            }, 50));
        }
        const browseButton = doc().getElementById("quick_view_go");
        if (browseButton) {
            browseButton.addEventListener("click", () => { browsePressedAt = Date.now(); }, true);
        }
        viewerReady().then(() => {
            watchViewport();
            pushSoon();
            // Tools already open at load (a `?tool=` link, a carried-over arrangement).
            const loader = global.PlexoraToolLoader;
            for (const name of (loader && loader.loadedTools ? loader.loadedTools() : [])) toolEntry(name);
        });
        const help = doc().getElementById("nav_tutorials");
        if (help) help.addEventListener("click", () => browse());
        const homeGuide = doc().getElementById("quick_view_guide");
        if (homeGuide) homeGuide.addEventListener("click", () => openGuide(IMPORT_GUIDE));
        const home = doc().getElementById("home_tutorial_start");
        if (home) home.addEventListener("click", () => start(FIRST_RUN));
        const homeSample = doc().getElementById("home_tutorial_sample");
        if (homeSample && sample.available()) {
            homeSample.hidden = false;
            homeSample.addEventListener("click", () => sample.open({ then: FIRST_RUN }));
        }
        const homeClose = doc().getElementById("home_tutorial_close");
        if (homeClose) {
            homeClose.addEventListener("click", () => {
                const row = doc().getElementById("home_tutorial");
                if (row) row.remove();
                request("PUT", "tutorials", { ops: [{ op: "seen", id: "home.welcome" }] }).catch(() => {});
            });
        }
        global.setTimeout(pageOffers, 0);
    }

    const publicApi = {
        start,
        open: openGuide,
        watch,
        part,
        openPart,
        /** Where a tutorial's video thumbnail is served (it ships beside the tutorial's YAML). */
        thumbnail: (id) => url(`tutorials/${encodeURIComponent(id)}/thumbnail`),
        browse,
        offer,
        catalog,
        find: (text) => request("GET", withDs(`tutorials/find?q=${encodeURIComponent(text || "")}`))
            .then((a) => a.results || []),
        fact(name, fn) {
            if (typeof fn !== "function") return () => {};
            facts.set(name, fn);
            pushSoon();
            return () => { if (facts.get(name) === fn) facts.delete(name); };
        },
        reveal(name, fn) {
            if (typeof fn !== "function") return () => {};
            reveals.set(name, fn);
            return () => { if (reveals.get(name) === fn) reveals.delete(name); };
        },
        entry,
        discover,
        /** Run a step's `reveal` list: what a plugin page's own host calls from its `reveal`. */
        runReveal,
        /** The sample project: `available()`, `info()`, `open({then, fresh})`. */
        sample,
        /** The folder Browse opens in while a tutorial runs (views/quickViewLanding.js). */
        browseStart,
        /** Ask the facts again now (a plugin whose state just changed). */
        refresh: pushSoon,
        /** Every tutorial-related setting and every record of progress, cleared. */
        async reset() {
            await request("PUT", "tutorials", { ops: [{ op: "reset" }] });
            catalogCache = null;
            const local = fv();
            local.offered = []; local.never = []; local.seen = []; local.started = []; local.active = null;
        },
        async setAuto(on) {
            await request("PUT", "tutorials", { ops: [{ op: "auto", auto: Boolean(on) }] });
            fv().auto = Boolean(on);
            if (guide && guide.prefs) guide.prefs.get();
        },
        /** Show or hide the guide icon on every tool. The attribute is what the page's CSS reads
         *  (`.plx-guide-icon`, main.css); base.html sets it at render. */
        async setIcons(on) {
            await request("PUT", "tutorials", { ops: [{ op: "icons", icons: Boolean(on) }] });
            fv().icons = Boolean(on);
            doc().documentElement.toggleAttribute("data-guide-icons-off", !on);
        },
        session: () => (guide ? guide.session() : null),
        PROVIDER,
        //: For tests/js/tutorials_probe.mjs.
        _internal: { mayOffer, computeState, matches, fillAll, keyWords, rebridge, provider },
    };

    global.PlexoraTutorials = publicApi;
    if (global.PlexoraGuide) register(global.PlexoraGuide);
    else (global.PlexoraGuideReady = global.PlexoraGuideReady || []).push(register);
})(typeof window !== "undefined" ? window : globalThis);
