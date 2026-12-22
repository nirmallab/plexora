/**
 * Does the Figure Builder plugin's client actually come up?
 *
 * A plugin's client is the list of plain <script> tags named by
 * `PLUGIN.scripts` (plexora/api/plugin.py), and nothing in the Python suite ever
 * runs them: pytest renders the panel's HTML and stops there. So the whole
 * client can be broken -- a file missing from the tuple, a class that throws the
 * moment it is constructed, a registration that never happens -- and every
 * server-side test still passes, with the failure appearing only as a panel that
 * renders and does nothing.
 *
 * This plugin adds a wrinkle the others do not have: two of its files SELF-BOOT
 * at the bottom, because they drive pages rather than tool panels. Those boots
 * run in this probe too, against a DOM where their root elements do not exist --
 * which is the case that matters, since every file loads on all three pages
 * and each controller has to stand down politely on the two that are not its
 * own. A controller that assumed its DOM would take the viewer's panel down with
 * it.
 *
 * What this checks, in the order it matters:
 *   1. every declared file parses and runs;
 *   2. each one defines the global the others reach for;
 *   3. the self-booting page controllers no-op when their page is absent;
 *   4. the workspace wires itself up on the page that IS its own, in the state
 *      it really boots in -- document not loaded yet;
 *   5. exactly one plugin registers, under the right name;
 *   6. a sidebar controller can be built from a real plugin context;
 *   7. the mm/label arithmetic the canvas depends on is right, since it is
 *      pure and nothing else in the suite executes it.
 *
 * The list is passed in by the Python test, which reads it off the descriptor,
 * so this probes what the server will really send.
 *
 * Run directly:
 *   node tests/js/figure_builder_boot_probe.mjs figureBuilderApi.js ...
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(REPO, "plexora/plugins/figure_builder/static");
const SCRIPTS = process.argv.slice(2);

const registered = [];
const requests = [];

/** A browser stand-in no wider than what these files touch at load time. */
function browserGlobals() {
    const node = () => ({
        style: {}, dataset: {}, files: [],
        classList: { add() {}, remove() {}, toggle() {} },
        append() {}, appendChild() {}, remove() {}, setAttribute() {},
        getAttribute: () => null, addEventListener() {}, click() {},
    });
    const timers = new Map();
    let nextTimer = 1;
    let clockNow = 0;
    const globals = {
        console, Math, Object, Array, Number, String, Boolean, JSON, Set, Map,
        Date, Promise, Error, TypeError, Uint8Array, Uint8ClampedArray, Infinity,
        URLSearchParams,
        // A clock the probe drives by hand. Going back to a capture waits for
        // the viewer to be QUIET rather than for it to say it has finished
        // moving, so a setTimeout that never fires would leave the landing
        // hanging -- and a real one would make the test wait out a debounce.
        setTimeout: (fn, ms) => {
            const id = nextTimer;
            nextTimer += 1;
            timers.set(id, { fn: fn, at: clockNow + (ms || 0) });
            return id;
        },
        clearTimeout: (id) => { timers.delete(id); },
        //: Advance the clock, running whatever comes due in the order it does.
        __tick: (ms) => {
            clockNow += ms;
            for (;;) {
                const due = Array.from(timers.entries())
                    .filter(([, t]) => t.at <= clockNow)
                    .sort((a, b) => a[1].at - b[1].at);
                if (!due.length) return;
                for (const [id, timer] of due) {
                    timers.delete(id);
                    timer.fn();
                }
            }
        },
        // figureSelect.js watches the sidebars for <select>s to replace.
        MutationObserver: class { observe() {} disconnect() {} takeRecords() { return []; } },
        requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
        fetch: async (url) => {
            requests.push(String(url));
            return { ok: true, status: 200, json: async () => ({}) };
        },
        Blob: class Blob {},
        URL: { createObjectURL: () => "blob:x", revokeObjectURL: () => {} },
        CustomEvent: class CustomEvent {
            constructor(type, init) { this.type = type; this.detail = (init || {}).detail; }
        },
        OpenSeadragon: {
            Rect: class Rect {
                constructor(x, y, width, height) {
                    Object.assign(this, { x, y, width, height });
                }
            },
            Point: class Point {
                constructor(x, y) { this.x = x; this.y = y; }
            },
        },
        document: {
            // readyState is deliberately not "loading": the self-booting files
            // then run their boot immediately, in this probe, which is the
            // whole point of checking them here.
            readyState: "complete",
            getElementById: () => null,
            querySelectorAll: () => [],
            querySelector: () => null,
            createElement: () => node(),
            addEventListener() {}, removeEventListener() {},
            body: node(),
            get activeElement() { return null; },
            title: "",
        },
    };
    globals.window = {
        Plexora: { registerPlugin: (definition) => registered.push(definition) },
        // Distinct on every call, unlike a constant: ids that collide are a
        // real failure mode -- a batch of captures whose panels all share one
        // id is a batch the server rejects -- and a stub that never varies
        // cannot see it.
        crypto: {
            randomUUID: (() => {
                let n = 0;
                return () => (n += 1).toString(16).padEnd(32, "0");
            })(),
        },
        PlexoraStatus: { begin: () => ({ done() {}, fail() {} }), track: async (l, p) => p },
        localStorage: {
            getItem: () => null, setItem() {}, removeItem() {},
        },
        // A real one, unlike localStorage above, because the note the
        // destination picker leaves for the figure page is the whole mechanism
        // by which captures reach a figure -- so what is in it, and WHEN, is
        // exactly what the canvas section below asserts.
        sessionStorage: (() => {
            const store = new Map();
            return {
                getItem: (key) => (store.has(key) ? store.get(key) : null),
                setItem: (key, value) => { store.set(key, String(value)); },
                removeItem: (key) => { store.delete(key); },
                clear: () => { store.clear(); },
            };
        })(),
        plexoraUrl: (path) => "/" + String(path || "").replace(/^\/+/, ""),
        // The same hand-driven clock as the bare globals above, because a
        // browser's `window.setTimeout` and its bare one ARE the same function
        // and code in this plugin reaches for both spellings. A window without
        // them is a stub that is missing something every page has, and the
        // failure is a TypeError during teardown rather than anything real.
        setTimeout: (fn, ms) => globals.setTimeout(fn, ms),
        clearTimeout: (id) => globals.clearTimeout(id),
        addEventListener() {}, removeEventListener() {},
        alert() {}, confirm: () => false, prompt: () => null,
        location: { href: "" },
        // Core's two page-lifecycle globals, guaranteed on every page by
        // base.html. Both are stubbed to their real no-viewer behaviour rather
        // than to something convenient:
        //
        //  - register() mounts immediately, which is what PlexoraPage does once
        //    the document has been parsed -- and is what these two controllers
        //    used to do for themselves on DOMContentLoaded.
        //  - go() sets location.href, which is exactly what the real router
        //    does when there is no live viewer to preserve. So the assertions
        //    below still read the destination off window.location and still
        //    describe what a browser would do.
        PlexoraPage: { register: (fn) => fn(), boot() {}, unmount() {} },
        PlexoraRouter: {
            go: (href) => { globals.window.location.href = href; },
            canRoute: () => false,
            datasource: () => "",
        },
    };
    // The files read `window.crypto` and bare `document`/`fetch` alike, which is
    // what a classic script sees in a browser.
    globals.crypto = globals.window.crypto;
    globals.plexoraUrl = globals.window.plexoraUrl;
    globals.PlexoraPage = globals.window.PlexoraPage;
    globals.PlexoraRouter = globals.window.PlexoraRouter;
    return globals;
}
/**
 * A DOM wide enough for the workspace to wire itself to.
 *
 * Every id resolves to a node rather than only the ones the template really
 * has. What is under test here is that the boot path RUNS, and nearly every
 * bind in it is `?.`-guarded, so a node invented for an id nobody renders
 * changes no outcome -- while insisting on the real list would mean restating
 * forty ids that workspace_body.html already owns, in a second place, for
 * nothing.
 */
function workspacePage() {
    const byId = new Map();
    const rect = () => ({ left: 0, top: 0, right: 900, bottom: 700,
                          width: 900, height: 700, x: 0, y: 0 });
    const context2d = () => ({
        setTransform() {}, clearRect() {}, beginPath() {}, moveTo() {}, lineTo() {},
        stroke() {}, fill() {}, fillRect() {}, fillText() {}, save() {}, restore() {},
        translate() {}, rotate() {}, scale() {}, drawImage() {}, putImageData() {},
        createImageData: (w, h) => ({ width: w, height: h,
                                      data: new Uint8ClampedArray(w * h * 4) }),
        measureText: () => ({ width: 8 }),
    });
    const make = (id, tag) => {
        const classes = new Set();
        const attributes = {};
        const element = {
            id: id || "", tagName: String(tag || "div").toUpperCase(),
            className: "", innerHTML: "", textContent: "", value: "", title: "",
            hidden: false, disabled: false, checked: false, width: 0, height: 0,
            // A real CSSStyleDeclaration answers setProperty/getPropertyValue,
            // which is how a custom property is written -- the workspace sets
            // `--fb-sidebar-w` on the root so the canvas can pad by it.
            style: (() => {
                const custom = {};
                return {
                    setProperty: (name, value) => { custom[name] = String(value); },
                    getPropertyValue: (name) => custom[name] || "",
                    removeProperty: (name) => { delete custom[name]; },
                };
            })(),
            dataset: {}, files: [], children: [], options: [],
            clientWidth: 900, clientHeight: 700, scrollLeft: 0, scrollTop: 0,
            classList: {
                add: (...names) => names.forEach((name) => classes.add(name)),
                remove: (...names) => names.forEach((name) => classes.delete(name)),
                contains: (name) => classes.has(name),
                toggle: (name, on) => {
                    const want = on === undefined ? !classes.has(name) : !!on;
                    if (want) classes.add(name); else classes.delete(name);
                    return want;
                },
            },
            append: (...kids) => { element.children.push(...kids); },
            appendChild: (kid) => { element.children.push(kid); return kid; },
            insertAdjacentHTML() {}, remove() {}, blur() {}, click() {},
            // Counted, not ignored: "the name is selected when a new figure
            // opens" is a claim about exactly these two calls, and a stub that
            // swallowed them could not tell it from nothing happening.
            focused: 0, selected: 0,
            focus() { element.focused += 1; },
            select() { element.selected += 1; },
            scrollTo() {}, scrollIntoView() {}, showModal() {}, close() {},
            setAttribute: (name, value) => { attributes[name] = String(value); },
            getAttribute: (name) => (name in attributes ? attributes[name] : null),
            removeAttribute: (name) => { delete attributes[name]; },
            addEventListener() {}, removeEventListener() {},
            querySelector: () => null, querySelectorAll: () => [],
            closest: () => null, contains: () => false,
            getBoundingClientRect: rect,
            getContext: () => context2d(),
        };
        return element;
    };
    return {
        readyState: "complete",
        getElementById: (id) => {
            if (!byId.has(id)) byId.set(id, make(id));
            return byId.get(id);
        },
        querySelector: () => null, querySelectorAll: () => [],
        createElement: (tag) => make("", tag),
        addEventListener() {}, removeEventListener() {},
        body: make("body"),
        activeElement: null,
        title: "",
    };
}


const ctx = createContext(browserGlobals());
const problems = [];
const loaded = [];

// Core's, not the plugin's: base.html loads services/viewerScene.js on every
// page before any plugin script, and FigureSchema/FigureScene delegate their
// viewport helpers to it. Run first and kept out of `loaded`, which the Python
// side compares with the plugin's own declared list.
const CORE_SCENE = join(REPO, "plexora/client/src/js/services/viewerScene.js");
runInContext(readFileSync(CORE_SCENE, "utf8"), ctx, { filename: CORE_SCENE });

for (const name of SCRIPTS) {
    try {
        runInContext(readFileSync(join(STATIC, name), "utf8"), ctx, { filename: name });
        loaded.push(name);
    } catch (error) {
        problems.push(`${name} failed to load: ${error.message}`);
        break;   // everything after it would fail for the same reason
    }
}

const report = { order: SCRIPTS, loaded, registered: [], problems };
// What loading alone asked for, before any block below builds a workspace on
// purpose (and that one, rightly, fetches its Assets).
const requestedByLoading = requests.slice();

// Every file loaded without throwing, which is the precondition for asking any
// of them a question. Recorded once rather than re-tested as `!problems.length`
// at each block, so that a problem FOUND by one block does not skip the next --
// the checks are independent and each of them is worth its own report line.
const booted = !problems.length;

if (booted) {
    // Loading without throwing is not the same as working: a file can define
    // its class fine and still refer to a name that does not exist yet when the
    // class is actually used.
    runInContext(
        "globalThis.__names = { FigureBuilderApi: typeof FigureBuilderApi,"
        + " FigureSchema: typeof FigureSchema,"
        + " FigureScene: typeof FigureScene,"
        + " FigureCaptureTool: typeof FigureCaptureTool,"
        + " FigureCaptureBoxes: typeof FigureCaptureBoxes,"
        + " FigureCaptureDock: typeof FigureCaptureDock,"
        + " FigureCaptureBin: typeof FigureCaptureBin,"
        + " FigureCaptureBinGrid: typeof FigureCaptureBinGrid,"
        + " FigureDestinationPicker: typeof FigureDestinationPicker,"
        + " FigureThumbnail: typeof FigureThumbnail,"
        + " FigureDocumentState: typeof FigureDocumentState,"
        + " FigureConfirm: typeof FigureConfirm,"
        + " FigureRichText: typeof FigureRichText,"
        + " FigureSelection: typeof FigureSelection,"
        + " FigureActions: typeof FigureActions,"
        + " FigureTextPanel: typeof FigureTextPanel,"
        + " FigureCanvas: typeof FigureCanvas,"
        + " FigureTextEditor: typeof FigureTextEditor,"
        + " FigureExportUi: typeof FigureExportUi,"
        + " FigureLibrary: typeof FigureLibrary,"
        + " FigureWorkspace: typeof FigureWorkspace,"
        + " FigureBuilderSidebarController: typeof FigureBuilderSidebarController };",
        ctx);
    for (const [name, kind] of Object.entries(ctx.__names)) {
        if (kind === "undefined") problems.push(`${name} was never defined`);
    }

    // The action registry is the one list the floating bar and the right-click
    // menu both render from, so a duplicate id or an action that cannot run is
    // a menu row that silently does nothing -- which is exactly the class of
    // bug the registry replaced.
    const registry = runInContext(`(() => {
        const seen = {};
        return FigureActions.ALL.map((action) => {
            const duplicate = seen[action.id] === true;
            seen[action.id] = true;
            return {
                id: action.id,
                duplicate: duplicate,
                surfaces: action.surface,
                hasLabel: typeof action.label === "string" && action.label.length > 0,
                hasApplies: typeof action.applies === "function",
                hasEnabled: typeof action.enabled === "function",
                // Every action either runs something, opens a popover, or is a
                // row inside a fold that opens one. Anything else is a button
                // with nothing behind it.
                actionable: typeof action.run === "function" || action.popover === true
                    || Boolean((FigureActions.GROUPS[action.group] || {}).collapse),
                // A bar button needs an icon; an overflow row is text only.
                iconed: !action.surface.includes("bar") || typeof action.icon === "string",
                // A sidebar action has to say WHICH group of the panel it
                // belongs to, because the panel asks by section. One that does
                // not is filtered out by forSidebar and disappears in silence
                // -- the exact failure mode the registry exists to stop,
                // arriving through the newest surface. (No back-ticks in here:
                // this comment is inside a template literal, where one closes
                // the string rather than quoting a name.)
                sectioned: !action.surface.includes("sidebar")
                    || typeof (action.sidebar || {}).section === "string",
            };
        });
    })()`, ctx);
    for (const entry of registry) {
        if (entry.duplicate) problems.push(`action ${entry.id} is declared twice`);
        if (!entry.hasLabel) problems.push(`action ${entry.id} has no label`);
        if (!entry.hasApplies) problems.push(`action ${entry.id} has no applies()`);
        if (!entry.hasEnabled) problems.push(`action ${entry.id} has no enabled()`);
        if (!entry.actionable) {
            problems.push(`action ${entry.id} neither runs nor opens a popover`);
        }
        if (!entry.iconed) problems.push(`action ${entry.id} is on the bar with no icon`);
        if (!entry.sectioned) {
            problems.push(`action ${entry.id} is on a sidebar with no`
                          + " sidebar.section to draw it in");
        }
        for (const surface of entry.surfaces) {
            if (!["bar", "overflow", "menu", "sidebar"].includes(surface)) {
                problems.push(`action ${entry.id} names an unknown surface ${surface}`);
            }
        }
    }

    // What the bar actually offers, for the selections that decide the rules.
    //
    // Two rules, and they pull in opposite directions, which is why this is
    // pinned rather than eyeballed.
    //
    // A generic action that cannot run does not sit on the bar greyed; it moves
    // into "More", where the row carries its own label. That was a complaint
    // about a real screen: selecting one caption gave five dead icons -- Align,
    // Distribute, Match size, Layout and Group all need two objects -- while
    // Duplicate and Delete sat behind the overflow, so the bar was mostly noise
    // and nothing on it was worth pressing.
    //
    // And a group may FOLD: Align, Distribute, Match size, Layout and Order are
    // one tile that opens all five, because five near-synonyms in a row is a
    // bar that has to be read every time. A fold is the dangerous half of this
    // pair, because a mistake in it drops a command from every surface at once
    // and the bar is where that is invisible -- it changes with the selection,
    // so a missing button reads as "not for this one". So what must stay true
    // is a REACHABILITY invariant: everything `applies` allowed is on the bar,
    // in the overflow, or inside a fold the bar is showing.
    const surfaces = runInContext(`(() => {
        const annotation = (id, type) => ({ annotation_id: id,
                                            type: type || "text", z: 1 });
        const state = {
            document: { annotations: { a1: annotation("a1"), a2: annotation("a2"),
                                       a3: annotation("a3"),
                                       l1: annotation("l1", "line"),
                                       l2: annotation("l2", "arrow") } },
            panel: () => null,
            source: () => null,
        };
        const canvas = { groupFor: () => null };
        const folds = Object.keys(FigureActions.GROUPS)
            .filter((name) => FigureActions.GROUPS[name].collapse);
        const look = (ids) => {
            const sel = FigureSelection.describe(ids, state, canvas);
            const context = { ids: ids, sel: sel, state: state,
                              canvas: canvas, handlers: {} };
            const names = (surface) => FigureActions.forSurface(surface, sel, context)
                .map((action) => action.id);
            const bar = FigureActions.forSurface("bar", sel, context);
            const inside = {};
            for (const name of folds) {
                inside[name] = FigureActions.forGroup(name, sel, context)
                    .map((action) => ({ id: action.id, live: action.isEnabled }));
            }
            return {
                bar: names("bar"),
                overflow: names("overflow"),
                // A folded tile is exempt: it is enabled when ANY member is, and
                // "no member can run" is a legitimate greyed tile rather than a
                // dead icon -- the popover behind it would be five greyed
                // sections, which is a truthful thing to open.
                dead: bar.filter((action) => !action.isEnabled)
                    .filter((action) => !String(action.id).startsWith("group:"))
                    .map((action) => action.id),
                folds: inside,
                applicable: FigureActions.ALL
                    .filter((action) => action.applies(sel, context))
                    .filter((action) => action.surface.some(
                        (surface) => surface !== "menu" && surface !== "sidebar"))
                    .map((action) => action.id),
            };
        };
        return { one: look(["a1"]), two: look(["a1", "a2"]),
                 three: look(["a1", "a2", "a3"]),
                 strokes: look(["l1", "l2"]) };
    })()`, ctx);

    if (surfaces.one.dead.length) {
        problems.push("the bar offers dead buttons on a single text box: "
                      + surfaces.one.dead.join(", "));
    }
    // What a single caption gets: the one thing that is about text, the fold,
    // and the three anyone does to any object. Five tiles and the overflow.
    for (const id of ["edit_text", "group:transform", "duplicate", "delete"]) {
        if (!surfaces.one.bar.includes(id)) {
            problems.push(`the bar dropped ${id} from a single text box`);
        }
    }
    // The fold is on the bar for every selection, because Order is live on one
    // object -- so nothing inside it ever has to be caught by the overflow.
    //
    // `transform` and `flip` are inside it too. They were a separate tile and a
    // command that did not exist; folding them in is what makes "where do I
    // type a width" and "which of these lines things up" one question with one
    // answer, and the check below is the one that would have caught either of
    // them being left outside as a second spatial tile.
    for (const selection of ["one", "two", "three", "strokes"]) {
        if (!surfaces[selection].bar.includes("group:transform")) {
            problems.push(`the Transform fold is missing from the bar for the`
                          + ` ${selection}-object selection`);
        }
        for (const id of ["align", "distribute", "resize", "layout", "arrange",
                          "transform", "flip"]) {
            if (surfaces[selection].bar.includes(id)) {
                problems.push(`${id} is folded and still drew its own tile for the`
                              + ` ${selection}-object selection`);
            }
            if (surfaces[selection].overflow.includes(id)) {
                problems.push(`${id} is folded and was also listed in the overflow`
                              + ` for the ${selection}-object selection, which is`
                              + " the same command in two places");
            }
        }
    }
    // Each of these needs more than one object, and `distribute` needs more than
    // two -- an equal gap between two things is the gap they already have. Now
    // that they are folded, "off the bar" and "back on it" is about whether the
    // ROW inside the fold is live rather than about which surface it is on.
    const live = (selection, id) =>
        (surfaces[selection].folds.transform.find((entry) => entry.id === id) || {}).live;
    for (const [id, needs] of [["align", "two"], ["resize", "two"],
                               ["layout", "two"], ["distribute", "three"]]) {
        if (live("one", id)) {
            problems.push(`${id} cannot run on one object and was offered live`);
        }
        if (!live(needs, id)) {
            problems.push(`${id} stayed greyed with ${needs} objects selected`);
        }
    }
    // Transform is the one member of this fold that needs exactly ONE object:
    // a single width for three of them is either a lie or a blank. It is the
    // mirror image of the four above, and it is why the fold is worth having --
    // whichever way the selection goes, something in here is live.
    if (!live("one", "transform")) {
        problems.push("Transform was greyed for the one object it can describe");
    }
    for (const selection of ["two", "three"]) {
        if (live(selection, "transform")) {
            problems.push(`Transform was offered live for the ${selection}-object`
                          + " selection, where there is no single width to show");
        }
    }
    // Flip needs something with a HANDEDNESS, or an arrangement to reverse. One
    // caption is neither: mirroring its glyphs is not what anyone means, so the
    // command would move the box onto itself and report success.
    if (live("one", "flip")) {
        problems.push("Flip was offered live for a single caption, which has"
                      + " nothing to mirror");
    }
    for (const selection of ["two", "strokes"]) {
        if (!live(selection, "flip")) {
            problems.push(`Flip stayed greyed for the ${selection}-object selection`);
        }
    }
    // Group is not folded -- it is an action on the objects rather than a way of
    // placing them -- so the old rule still holds for it exactly.
    if (surfaces.one.bar.includes("group")) {
        problems.push("group cannot run on one object and was on the bar for one");
    }
    if (!surfaces.one.overflow.includes("group")) {
        problems.push("group left the bar and was not caught by the overflow");
    }
    if (!surfaces.two.bar.includes("group")) {
        problems.push("group stayed off the bar with two objects selected");
    }
    // Two lines are two objects and are not two things to line up: a line's
    // `w_mm`/`h_mm` are the components of a vector rather than a size, so
    // `FigureCanvas.arrangeItems` leaves them out and these four commands have
    // nothing to act on. The predicate used to read `count > 1`, which put all
    // four on the bar, live, doing nothing when pressed.
    for (const id of ["align", "resize", "layout", "distribute"]) {
        if (live("strokes", id)) {
            problems.push(`${id} was live for a selection of lines, which it`
                          + " cannot arrange");
        }
    }

    for (const selection of ["one", "two", "three", "strokes"]) {
        const reachable = new Set(
            surfaces[selection].bar.concat(surfaces[selection].overflow));
        for (const fold of Object.values(surfaces[selection].folds)) {
            for (const member of fold) reachable.add(member.id);
        }
        for (const id of surfaces[selection].applicable) {
            if (!reachable.has(id)) {
                problems.push(`${id} applies to the ${selection}-object selection`
                              + " but is on neither the bar, the overflow, nor a fold");
            }
        }
    }

    // Every bar button now carries a WORD as well as an icon, so every action
    // that can reach the bar has to have one short enough to sit UNDER one.
    // "Title, label and numbering" under a glyph is a button as wide as the
    // page, which is what `short` exists to prevent -- and an action that
    // forgets it gets the full label silently.
    const words = runInContext(`(() => FigureActions.ALL
        .filter((action) => action.surface.includes("bar"))
        .map((action) => ({ id: action.id,
                            word: action.short || action.label })))()`, ctx);
    for (const entry of words) {
        if (entry.word.length > 12) {
            problems.push(`${entry.id} prints "${entry.word}" on the bar, which is`
                          + " too long to sit beside an icon -- it needs a `short`");
        }
    }

    // Arrange offers four commands and every one of them has to exist, run and
    // carry an icon. The popover reads this list, and so does the right-click
    // menu, which is the whole reason it is a list rather than two hand-typed
    // rows in each.
    const arrange = runInContext(`(() => FigureActions.ARRANGE.map((id) => {
        const action = FigureActions.byId(id);
        return { id: id, found: Boolean(action),
                 runs: Boolean(action && action.run),
                 iconed: Boolean(action && action.icon),
                 shortcut: Boolean(action && /\\u2318/.test(action.shortcut || "")) };
    }))()`, ctx);
    if (arrange.length !== 4) {
        problems.push(`Arrange offers ${arrange.length} commands, expected 4`);
    }
    for (const entry of arrange) {
        if (!entry.found) problems.push(`Arrange names ${entry.id}, which is not an action`);
        else if (!entry.runs) problems.push(`Arrange's ${entry.id} has nothing to run`);
        else if (!entry.iconed) problems.push(`Arrange's ${entry.id} has no icon`);
        else if (!entry.shortcut) problems.push(`Arrange's ${entry.id} names no shortcut`);
    }

    // No action may carry its shortcut inside its label any more. They were
    // written that way -- `label: "Group  \u2318G"` -- and splitting the key
    // into its own column is what lets a menu range the labels left and the
    // keys right. One left behind would print its key twice: once in the middle
    // of the row as part of the label, once again against the right edge.
    const keys = runInContext(`(() => FigureActions.ALL.map((action) => ({
        id: action.id, label: action.label,
        shortcut: action.shortcut || null })))()`, ctx);
    for (const entry of keys) {
        if (/[\u2318\u21e7\u2325\u232b]/.test(entry.label)) {
            problems.push(`${entry.id}'s label still has the shortcut in it:`
                          + ` "${entry.label}" -- it belongs in \`shortcut\``);
        }
    }

    // The unit table is written out in two places -- the View menu owns the
    // preference, and the Transform popover has to convert without depending on
    // a View menu that may not have been built yet. Two copies of a conversion
    // factor is exactly the kind of thing that drifts silently, so it is pinned
    // rather than trusted.
    const units = runInContext(`(() => {
        const view = FigureViewOptions.UNITS;
        const bar = FigureContextBar.UNITS;
        return Object.keys(view).concat(Object.keys(bar)).map((name) => ({
            name: name,
            same: Boolean(view[name] && bar[name]
                          && view[name].per === bar[name].per
                          && view[name].label === bar[name].label),
        }));
    })()`, ctx);
    for (const unit of units) {
        if (!unit.same) {
            problems.push(`the bar and the View menu disagree about the unit "`
                          + `${unit.name}"`);
        }
    }

    // Z-order, which is the one part of stacking that is arithmetic. `front`
    // and `back` are obvious; the two RELATIVE commands are not, and the bug
    // they exist to avoid -- a pair of adjacent objects swapping places because
    // each member was stepped on its own -- shows up only on the second press.
    const stack = runInContext(`(() => {
        const items = ["a", "b", "c", "d"];
        const move = (chosen, command, from) => FigureCanvas.reordered(
            from || items, new Set(chosen), command, (item) => item);
        const twice = move(["a", "b"], "forward", move(["a", "b"], "forward"));
        return {
            front: move(["b"], "front"),
            back: move(["c"], "back"),
            forward: move(["b"], "forward"),
            backward: move(["c"], "backward"),
            // Already at the top / already at the bottom: nothing to do, and
            // saying so is what stops a no-op writing a revision.
            topmost: move(["d"], "forward"),
            bottommost: move(["a"], "backward"),
            alone: move(["a"], "front", ["a"]),
            // A split selection jumps what sits BETWEEN its halves rather than
            // closing up around it.
            split: move(["a", "c"], "forward"),
            // ...and stays in its own order after two presses.
            block: twice,
        };
    })()`, ctx);
    const said = (value) => (value === null ? "nothing" : value.join(""));
    for (const [name, want] of [["front", "acdb"], ["back", "cabd"],
                                ["forward", "acbd"], ["backward", "acbd"],
                                ["topmost", "nothing"], ["bottommost", "nothing"],
                                ["alone", "nothing"], ["split", "bdac"],
                                ["block", "cdab"]]) {
        if (said(stack[name]) !== want) {
            problems.push(`reordered(${name}) gave ${said(stack[name])}, expected ${want}`);
        }
    }

    // The text sidebar, rendered.
    //
    // Its markup is built from one template literal and read by nobody until it
    // is on screen, so the things that go wrong with it go wrong silently. Two
    // of them already did.
    //
    // The render is caught rather than allowed to throw, because this probe
    // reports by writing JSON at the end: an uncaught error here produces no
    // report at all, and the twenty checks above it are lost along with this
    // one. `test_the_probe_catches_a_file_dropped_from_the_descriptor` runs the
    // whole probe with a file deliberately missing, so that is not a
    // hypothetical.
    const panel = runInContext(`(() => {
        try {
            const root = { innerHTML: "", addEventListener() {},
                           querySelector: () => null, contains: () => false };
            const annotation = {
                annotation_id: "t1", type: "text", text: "Fig. 1a",
                style: { font_family: "Helvetica", font_size_pt: 14,
                         color: "#000000", align: "left", valign: "top",
                         line_height: 1.2, autofit: true },
            };
            const panel = new FigureTextPanel({
                root: root, canvas: null, state: {
                    document: { annotations: { t1: annotation } },
                },
            });
            panel.update(["t1"]);
            return { markup: root.innerHTML };
        } catch (error) {
            return { failed: String(error && error.message) };
        }
    })()`, ctx);

    if (panel.failed) {
        problems.push("the text panel would not render: " + panel.failed);
    } else {
        textPanelChecks(panel.markup);
    }
}

/** Kept out of the block above so that a panel which failed to render at all
 *  reports that once, rather than four times over an empty string. */
function textPanelChecks(panel) {

    // A number input reports \`selectionStart\` as null, so the panel could not
    // put the caret back after its own redraw: typing "20" left 02 in the field,
    // because the second digit went in at offset 0. The platform spinners were
    // already suppressed in CSS, so the type was buying nothing but that.
    const size = /<input[^>]*data-field="size_pt"[^>]*>/.exec(panel)
        || /<input[^>]*id="fb_text_size"[^>]*>/.exec(panel);
    if (!size) {
        problems.push("the text panel has no size field at all");
    } else if (/type="number"/.test(size[0])) {
        problems.push("the size field is type=\"number\" again, which reports"
                      + " selectionStart as null -- typing 20 gives 02");
    }

    // The well is an element that draws nothing but its own colour, so it is
    // invisible when it is broken rather than absent. It went missing once
    // already, to a `width: auto` sorted below an `inline-size: 40px` in the
    // same block -- and now that it paints itself from a custom property rather
    // than from a `value`, an empty one is the same silent nothing.
    const well = /<button[^>]*data-swatch="color"[^>]*>/.exec(panel);
    if (!well) {
        problems.push("the text panel has no colour well");
    } else if (!/--fb-well-color:#[0-9a-f]{6}/i.test(well[0])) {
        problems.push("the text panel's colour well carries no colour to draw");
    }

    // American spellings throughout the interface, which is the user's. The
    // identifiers stay as they are -- `colourPopover`, `colourPicked` -- because
    // renaming those is a different change and touches no label.
    for (const [wrong, right] of [["Colour", "Color"], ["Centre", "Center"]]) {
        if (panel.includes(wrong)) {
            problems.push(`the text panel says "${wrong}" where it should say`
                          + ` "${right}"`);
        }
    }
}

if (booted) {
    // The page controllers already ran their boot when their file loaded, with
    // no root element present. Reaching here at all means neither threw; this
    // pins that they answered "not my page" rather than half-initialising.
    try {
        runInContext(
            "globalThis.__booted = { library: FigureLibrary.boot(), workspace: FigureWorkspace.boot() };",
            ctx);
        if (ctx.__booted.library !== null || ctx.__booted.workspace !== null) {
            problems.push("a page controller booted on a page that is not its own");
        }
    } catch (error) {
        problems.push(`a page controller threw when its page was absent: ${error.message}`);
    }

    // ...and the page that IS one controller's own.
    //
    // The check above proves the two controllers stand down politely. This
    // proves the one that does not stand down actually comes up -- and comes up
    // in the state it really boots in, which is with `state.load()` still in
    // flight and the document therefore null. The whole of setup() runs in that
    // window: the canvas, the context bar, the View menu's margins and rulers
    // are all wired against a figure that has not arrived. One dereference in
    // there takes the entire page down, silently, because nothing after the
    // throw ever runs -- no tray, no topbar, no load. That shipped once.
    //
    // setup() rather than boot() because boot() also starts the load, and this
    // probe is synchronous: awaiting it would mean either a fixture document
    // restated from the schema or a promise settling after the report was
    // written.
    const emptyDom = ctx.document;
    try {
        ctx.document = workspacePage();
        ctx.window.devicePixelRatio = 1;
        runInContext(
            "globalThis.__workspace = (() => {"
            + " const w = new FigureWorkspace({ figureId: 'fig_probe' });"
            + " w.setup();"
            + " const wired = { canvas: !!w.canvas, contextBar: !!w.contextBar,"
            + "   contextMenu: !!w.contextMenu, viewOptions: !!w.viewOptions,"
            + "   quickEdit: !!w.quickEdit, exportUi: !!w.exportUi };"
            // Rulers and the grid are off by default, so a default boot never
            // reaches the code that draws them -- but a preference is per
            // machine and permanent, so somebody who turned them on once has
            // them on for every figure they open afterwards, including the
            // first paint of an empty one.
            + " w.viewOptions.pick('rulers');"
            + " w.viewOptions.pick('grid');"
            + " const page = w.canvas.page;"
            // The View menu is built from preferences rather than from the
            // document, so it can be asked for before one has loaded -- which
            // the page menu, counting pages, cannot.
            + " const viewMenu = w.viewOptions.menuEntries()"
            + "   .map((e) => e.act || 'separator');"
            // A change can arrive with nothing in it: a figure whose read failed
            // emits one too.
            + " w.render();"
            // A figure the server had to invent a name for opens with that
            // name selected, so the first keystroke replaces it. A figure
            // somebody has named does not: that would take the keyboard off
            // the canvas every time they opened their own work.
            + " const titleEl = document.getElementById('fb_title');"
            + " titleEl.value = 'Untitled Figure 3';"
            + " w.inviteRename();"
            + " const placeholder = { focused: titleEl.focused,"
            + "                       selected: titleEl.selected };"
            + " titleEl.value = 'CD8 at the invasive margin';"
            + " w.inviteRename();"
            + " const named = { focused: titleEl.focused,"
            + "                 selected: titleEl.selected };"
            + " w.destroy();"
            + " return { wired, page, viewMenu, placeholder, named,"
            + "          document: w.state.document || null }; })();",
            ctx);
        const workspace = ctx.__workspace;
        for (const [part, built] of Object.entries(workspace.wired)) {
            if (!built) problems.push(`the workspace came up without its ${part}`);
        }
        // "Page background…" has ONE home. It had three -- the page menu, this
        // one, and the canvas right-click -- which is three places to look for
        // one setting about one page, and three to keep in step.
        if (workspace.viewMenu.includes("background")) {
            problems.push("the View menu still offers Page background, which the"
                          + " page menu owns");
        }
        // Units is chosen by name rather than cycled. Cycling meant the only
        // discoverable control for the setting was one that could not be aimed:
        // to reach millimetres you pressed a row labelled "Units: pt" and found
        // out afterwards where it had landed.
        if (!workspace.viewMenu.includes("units")) {
            problems.push("the View menu no longer offers Units at all");
        }
        if (workspace.document !== null) {
            problems.push("the workspace had a document before it had loaded one");
        }
        // Null is the answer the whole boot depends on: `render`, `zoomToFit`
        // and the margins all test it, and all of them run before the load
        // returns.
        if (workspace.page !== null) {
            problems.push("the canvas claimed a page with no document loaded");
        }
        if (workspace.placeholder.focused !== 1 || workspace.placeholder.selected !== 1) {
            problems.push("a generated figure name is not selected on open: "
                          + JSON.stringify(workspace.placeholder));
        }
        // Still 1 and 1 from the call before it: the second call did nothing.
        if (workspace.named.focused !== 1 || workspace.named.selected !== 1) {
            problems.push("opening a named figure steals the keyboard: "
                          + JSON.stringify(workspace.named));
        }
    } catch (error) {
        problems.push(`the workspace threw while coming up: ${error.message}`);
    } finally {
        ctx.document = emptyDom;
    }


    if (registered.length !== 1) {
        problems.push(`expected exactly one plugin registration, got ${registered.length}`);
    } else if (registered[0].name !== "figure_builder") {
        problems.push(`registered under the wrong name: ${registered[0].name}`);
    } else if (registered[0].ownsCellLayer !== false) {
        problems.push("figure_builder must not claim the cell layer");
    }

    try {
        runInContext(
            "globalThis.__built = (() => {"
            + " const c = new FigureBuilderSidebarController({ url: (p) => '/' + p,"
            + "   datasource: 'demo', config: { width: 100, height: 100 },"
            + "   viewer: null, onCleanup() {} });"
            + " c.setup();"
            + " return { datasource: c.datasource, figureId: c.figureId,"
            + "          hasApi: typeof c.api.listFigures === 'function' }; })();",
            ctx);
    } catch (error) {
        problems.push(`a controller could not be built: ${error.message}`);
    }

    // Capture mode does not need a figure. Asked as a behaviour rather than
    // read off the source, because "the button is enabled" and "the tool arms"
    // are different claims and only the second one is the feature.
    try {
        runInContext(
            "globalThis.__armed = (() => {"
            + " const osd = { addHandler() {}, removeHandler() {}, canvas: { style: {},"
            + "   getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }) } };"
            + " const c = new FigureBuilderSidebarController({ url: (p) => '/' + p,"
            + "   datasource: 'demo', config: { width: 4000, height: 3000 },"
            + "   viewer: { viewer: osd }, onCleanup() {} });"
            + " c.toggleCapture();"
            + " const withNoFigure = c.capture.active && c.figureId === null;"
            + " c.toggleCapture();"
            + " const offAgain = c.capture.active === false;"
            + " c.editing = { panelId: 'pnl_1' };"
            + " c.toggleCapture();"
            + " const whileEditing = c.capture.active;"
            + " return { withNoFigure, offAgain, whileEditing }; })();",
            ctx);
        const armed = ctx.__armed;
        if (!armed.withNoFigure) {
            problems.push("capture mode refused to arm without a figure");
        }
        if (!armed.offAgain) problems.push("the toggle did not stand capture mode down");
        // The viewer is showing a panel's borrowed scene while an edit session
        // runs. A capture taken then is a panel of somebody else's view, and
        // nothing on screen would say so.
        if (armed.whileEditing) {
            problems.push("capture mode armed while a panel's view was loaded");
        }
        report.armed = armed;
    } catch (error) {
        problems.push(`capture mode threw: ${error.message}`);
    }

    // "Open in Main Viewer" from the figure canvas leaves a note and comes
    // here. Core's boot lifecycle (applyOrDefault) and onShow BOTH read the
    // note, in whichever order the page settles, and only the first finds it.
    // The second used to adopt(null), clearing the figure and the panel while
    // the first was still opening the figure -- so the edit the canvas asked
    // for never started. Both orders, because the race goes either way.
    try {
        runInContext(
            "globalThis.__pending = (() => {"
            + " const NOTE = 'plexora:figure-builder-pending';"
            + " const run = (first) => {"
            + "   const c = new FigureBuilderSidebarController({ url: (p) => '/' + p,"
            + "     datasource: 'demo', config: { width: 4000, height: 3000 },"
            + "     viewer: null, onCleanup() {} });"
            + "   c.figures = [{ figure_id: 'fig_abc', readable: true }];"
            + "   c.loadCaptures = () => Promise.resolve();"
            // The figure never finishes opening inside this check: the race
            // is the second reader arriving while it is still loading.
            + "   const opened = []; c.openFigure = (id) => { opened.push(id); };"
            + "   window.sessionStorage.setItem(NOTE, JSON.stringify({ figure_id: 'fig_abc',"
            + "     panel_id: 'pnl_1', mode: 'update', return_to: 'canvas' }));"
            + "   const showSide = () => { const p = c.takePendingEdit(); if (p) c.adopt(p); else c.render(); };"
            + "   if (first === 'boot') { c.applyOrDefault(); showSide(); }"
            + "   else { showSide(); c.applyOrDefault(); }"
            + "   return { opened: opened.length, figureId: c.figureId,"
            + "     panelId: c.pendingPanelId, returnTo: c.pendingEdit && c.pendingEdit.return_to }; };"
            + " return { bootFirst: run('boot'), showFirst: run('show') }; })();",
            ctx);
        const pending = ctx.__pending;
        for (const [order, got] of Object.entries(pending)) {
            if (got.opened !== 1 || got.figureId !== "fig_abc" || got.panelId !== "pnl_1"
                    || got.returnTo !== "canvas") {
                problems.push(`the canvas's edit request was lost (${order}): `
                              + JSON.stringify(got));
            }
        }
        report.pending = pending;
    } catch (error) {
        problems.push(`the pending edit threw: ${error.message}`);
    }

    // Editing a panel, then opening another tool over Figure Builder -- Cell
    // Explorer, to add the overlay the dock tells the user to adjust "as
    // usual". The edit must survive, the panel's outline must stay on the
    // image, and the outline must take no click or key meant for that tool.
    try {
        runInContext(
            "globalThis.__hidden = (() => {"
            + " const handlers = {};"
            + " const osd = { addHandler(n, f) { (handlers[n] = handlers[n] || []).push(f); },"
            + "   removeHandler(n, f) { handlers[n] = (handlers[n] || []).filter((h) => h !== f); },"
            + "   canvas: { style: {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }) } };"
            + " const c = new FigureBuilderSidebarController({ url: (p) => '/' + p,"
            + "   datasource: 'demo', config: { width: 4000, height: 3000 },"
            + "   viewer: { viewer: osd }, onCleanup() {} });"
            + " c.loadCaptures = () => Promise.resolve();"
            + " c.fetchSaved = () => Promise.resolve([]);"
            + " let dockArmed = null; const render = c.dock.render.bind(c.dock);"
            + " c.dock.render = (state) => { dockArmed = state.armed; return render(state); };"
            + " c.editing = { panelId: 'pnl_1', returnTo: 'canvas' };"
            + " c.capture.arm(); c.capture.setFraming(true);"
            + " c.capture.box = { x: 100, y: 100, width: 200, height: 200 };"
            + " c.onHide();"
            + " const hidden = { editing: Boolean(c.editing), armed: c.capture.active,"
            + "   passive: c.capture.passive, dockArmed, handlers: (handlers['canvas-press'] || []).length };"
            + " c.capture.keyDown({ key: 'Escape', code: 'Escape', preventDefault() {} });"
            + " hidden.afterEsc = c.capture.active;"
            + " const box = JSON.stringify(c.capture.box);"
            + " c.capture.framePointerDown({ target: { closest: () => null }, pointerId: 1,"
            + "   clientX: 150, clientY: 150, preventDefault() {} });"
            + " hidden.grabbed = Boolean(c.capture._pointer);"
            + " hidden.boxKept = JSON.stringify(c.capture.box) === box;"
            + " c.onShow();"
            + " const shown = { editing: Boolean(c.editing), armed: c.capture.active,"
            + "   passive: c.capture.passive };"
            // Not editing: hiding still stands the frame down, as before.
            + " c.editing = null; c.onHide();"
            + " const plain = { armed: c.capture.active };"
            + " return { hidden, shown, plain }; })();",
            ctx);
        const hidden = ctx.__hidden;
        if (!hidden.hidden.editing) {
            problems.push("opening another tool ended the panel edit");
        }
        if (!hidden.hidden.armed || !hidden.hidden.passive) {
            problems.push("the panel's outline left the image when another tool opened: "
                          + JSON.stringify(hidden.hidden));
        }
        if (hidden.hidden.dockArmed !== false) {
            problems.push("the dock still described capture mode with another tool in front");
        }
        if (!hidden.hidden.afterEsc) {
            problems.push("Esc meant for the tool in front took the panel's outline away");
        }
        if (hidden.hidden.grabbed || !hidden.hidden.boxKept) {
            problems.push("a click meant for the tool in front grabbed the panel's outline");
        }
        if (!hidden.shown.editing || !hidden.shown.armed || hidden.shown.passive) {
            problems.push("coming back to Figure Builder did not make the outline live again: "
                          + JSON.stringify(hidden.shown));
        }
        if (hidden.plain.armed) {
            problems.push("hiding Figure Builder outside an edit left capture mode on");
        }
        report.hidden = hidden;
    } catch (error) {
        problems.push(`switching tools during an edit threw: ${error.message}`);
    }

    // Going back to a capture. Two claims, and the second one is the whole
    // reason the first is useful: the viewer moves to the region, and NOTHING
    // about the rendering is put back. A "go back" that restored the captured
    // channels would make "same field, different rendering" -- two panels of
    // one region under two colour schemes -- impossible to reach by the obvious
    // route, and would silently rewrite the user's colours while it did it.
    try {
        runInContext(
            "globalThis.__selection = (() => {"
            + " const fitted = []; let restores = 0; let shift = 0;"
            + " const handlers = {};"
            + " const item = { source: { getImagePixel: (_i, p) => [p.x * 5, p.y * 5] },"
            + "   imageToViewportRectangle: (r) => ({ r, getTopLeft: () => ({ x: r.x / 4000, y: r.y / 3000 }),"
            + "     getBottomRight: () => ({ x: (r.x + r.width) / 4000, y: (r.y + r.height) / 3000 }) }) };"
            + " const osd = { addHandler(n, f) { (handlers[n] = handlers[n] || []).push(f); },"
            + "   removeHandler(n, f) { handlers[n] = (handlers[n] || []).filter((h) => h !== f); },"
            + "   world: { getItemAt: () => item },"
            + "   viewport: { fitBounds: (b) => fitted.push(b.r),"
            + "     pixelFromPoint: (p) => ({ x: p.x * 800 + shift, y: p.y * 600 }) },"
            + "   canvas: { style: {}, getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }) } };"
            + " const fire = (n) => (handlers[n] || []).slice().forEach((fn) => fn());"
            // How the viewer really arrives, and the whole point of this
            // fixture: it says `animation-finish` and then MOVES AGAIN, because
            // OpenSeadragon pulls the viewport back inside its constraints
            // afterwards. Landing the frame on the first of those two arrivals
            // put it three pixels off the region and the lock -- which is what
            // the selection is -- broke before the user could see it was made.
            + " const arrive = () => { shift = 40; fire('animation');"
            + "   shift = 3; fire('animation-finish');"
            + "   shift = 0; fire('animation'); };"
            + " const c = new FigureBuilderSidebarController({ url: (p) => '/' + p,"
            + "   datasource: 'demo', config: { width: 4000, height: 3000 },"
            + "   viewer: { viewer: osd }, onCleanup() {} });"
            + " const restore = FigureScene.restore;"
            + " FigureScene.restore = async () => { restores += 1; return null; };"
            + " c.captures = [{ id: 'cap_1', checked: true, fresh: true, url: null,"
            + "     scene: { viewport: { x: 1000, y: 750, w: 2000, h: 1500 } } },"
            + "   { id: 'cap_2', checked: false, fresh: true, url: null,"
            + "     scene: { viewport: { x: 0, y: 0, w: 400, h: 300 } } }];"
            // NOT armed first. Clicking a capture is what arms it -- everything
            // going back to a region does is invisible with the mode off.
            + " const armedBefore = c.capture.active;"
            + " c.selectCapture('cap_1');"
            // Armed and highlighted the instant it is clicked, before the
            // viewer has gone anywhere: the click has to look like it did
            // something while the flight is still in the air.
            + " const atOnce = { armed: c.capture.active, selected: c.selected };"
            + " arrive(); __tick(200);"
            + " const answer = { armedBefore, atOnce, armedAfter: c.capture.active,"
            + "   selected: c.selected, fitted: fitted.length, restores,"
            + "   frame: c.capture.box, pinned: c.capture.pinned, checked: c.checkedCount(),"
            + "   framing: fitted[0] ? { x: fitted[0].x, y: fitted[0].y,"
            + "     w: fitted[0].width, h: fitted[0].height } : null };"
            + " c.selectCapture('no_such_capture');"
            + " answer.stillSelected = c.selected;"
            // A nudge -- the viewer's own settling, a small pan. The region is
            // still somewhere a frame can sit, so the frame follows it and the
            // capture stays selected.
            + " shift = 120; fire('animation');"
            + " answer.afterNudge = { pinned: c.capture.pinned, selected: c.selected,"
            + "   frame: c.capture.box };"
            // Navigating away. The region can no longer be framed inside the
            // viewer, so the lock goes and takes the selection with it.
            + " shift = 700; fire('animation');"
            + " answer.afterMoving = { pinned: c.capture.pinned, selected: c.selected };"
            + " FigureScene.restore = restore;"
            + " return answer; })();",
            ctx);
        const selection = ctx.__selection;
        // Clicking a capture arms the shutter. Without this the click moves the
        // viewer and leaves nothing on screen saying why -- no frame, no lock,
        // and the one control that would show either still switched off.
        if (selection.armedBefore !== false) {
            problems.push("the fixture started with capture mode already on");
        }
        if (selection.armedAfter !== true) {
            problems.push("selecting a capture did not turn capture mode on");
        }
        // Both of them the instant the thumbnail is clicked, while the viewer is
        // still flying: a click whose only visible effect arrives half a second
        // later reads as a click that missed.
        if (selection.atOnce.armed !== true || selection.atOnce.selected !== "cap_1") {
            problems.push(`clicking a capture did not take effect at once: `
                + JSON.stringify(selection.atOnce));
        }
        // And it is still selected once the viewer has finished arriving --
        // including the second, smaller arrival after `animation-finish`, which
        // used to break the lock and take the selection with it.
        if (selection.selected !== "cap_1") {
            problems.push(`selecting a capture did not select it: ${selection.selected}`);
        }
        if (selection.fitted !== 1) {
            problems.push(`the viewer was not put back over the region (${selection.fitted} moves)`);
        }
        if (selection.restores !== 0) {
            problems.push("going back to a capture restored its rendering state");
        }
        // The frame lands ON the region, which is what makes the next capture
        // of it pixel-for-pixel concordant with the first.
        const frame = selection.frame || {};
        if (frame.x !== 200 || frame.y !== 150 || frame.width !== 400 || frame.height !== 300) {
            problems.push(`the frame did not land on the region: ${JSON.stringify(frame)}`);
        }
        // A strip and a canvas that disagree about what exists is worse than
        // either answer, so an id that is not in the strip selects nothing
        // rather than clearing what was.
        if (selection.stillSelected !== "cap_1") {
            problems.push("an unknown capture id changed the selection");
        }
        // Aiming the shutter at a capture is NOT ticking it: the strip holds
        // two and one of them is ticked, and clicking the other one did not
        // change that. One control doing both would mean going back to look at
        // a region also changed what was about to be added to a figure.
        if (selection.checked !== 1) {
            problems.push(`aiming at a capture changed what was ticked: ${selection.checked}`);
        }
        // With room around it, not filling the window: the capture is 2000x1500
        // and the viewer is put over 4000x3000 of the slide centred on it.
        const framing = selection.framing || {};
        if (framing.x !== 0 || framing.y !== 0 || framing.w !== 4000 || framing.h !== 3000) {
            problems.push(`going back did not leave room around the region: ${JSON.stringify(framing)}`);
        }
        // The lock is what makes the next shot the SAME region rather than a
        // fresh reading off the screen -- a pixel or two out, and only in the
        // file.
        const pin = selection.pinned || {};
        if (pin.x !== 1000 || pin.y !== 750 || pin.w !== 2000 || pin.h !== 1500) {
            problems.push(`the frame did not lock onto the region: ${JSON.stringify(pin)}`);
        }
        // A viewer that moves a little does NOT cost the user the capture they
        // just clicked. The lock is on a region and the frame is how that region
        // is shown, so the frame follows it -- which is also what makes the lock
        // survive the movement nobody asked for: OpenSeadragon's own settling
        // after a flight, a nudge, a resize.
        const nudged = selection.afterNudge || {};
        if (!nudged.pinned || nudged.selected !== "cap_1") {
            problems.push(`a nudge cost the user the capture: ${JSON.stringify(nudged)}`);
        }
        if (!nudged.frame || nudged.frame.x !== 320) {
            problems.push(`the frame did not follow the region: ${JSON.stringify(nudged.frame)}`);
        }
        // And it lets go once the region can no longer be framed at all, taking
        // the strip's active item and the box's highlight with it: all three
        // mean "the shutter will take this one", so they cannot disagree. That
        // is also what keeps a following frame inside the viewer, since
        // #openseadragon_wrapper does not clip.
        if (selection.afterMoving.pinned !== null) {
            problems.push("the frame stayed locked after the viewer moved");
        }
        if (selection.afterMoving.selected !== null) {
            problems.push("the selection outlived the lock it was showing");
        }
        report.selection = selection;
    } catch (error) {
        problems.push(`selecting a capture threw: ${error.message}`);
    }

    // "Figure Canvas" leaves the viewer for the figure's own page, having asked
    // which figure exactly once.
    //
    // This section used to assert the opposite order. Unattached captures were
    // page memory, so everything waiting had to be WRITTEN INTO a figure before
    // the page could change, and a write that failed had to cancel the trip.
    // Captures are in the bin now, so what has to be true is:
    //
    //   1. the picker is asked about the ticked captures and nothing else;
    //   2. the adoption note exists BEFORE the navigation -- the figure page
    //      reads it on arrival, and a note written after `location.href` is a
    //      note for a page that has already booted;
    //   3. a dismissed picker changes nothing at all: no note, no navigation,
    //      no figure created.
    try {
        runInContext(
            "globalThis.__canvas = (() => {"
            + " const osd = { addHandler() {}, removeHandler() {}, canvas: { style: {},"
            + "   getBoundingClientRect: () => ({ left: 0, top: 0, width: 800, height: 600 }) } };"
            + " const order = [];"
            + " const NOTE = FigureCaptureBin.ADOPT_KEY;"
            + " const build = () => { const c = new FigureBuilderSidebarController({"
            + "     url: (p) => '/' + p, datasource: 'demo', config: { width: 4000, height: 3000 },"
            + "     viewer: { viewer: osd }, onCleanup() {} });"
            // Two in the strip and ONE ticked, which is what makes the count
            // the picker is asked about mean something.
            + "   c.captures = [{ id: 'cap_1', checked: true, fresh: true, url: null,"
            + "       scene: { viewport: { x: 0, y: 0, w: 10, h: 8 } } },"
            + "     { id: 'cap_2', checked: false, fresh: true, url: null,"
            + "       scene: { viewport: { x: 0, y: 0, w: 10, h: 8 } } }];"
            + "   c.api.listFigures = async () => ({ ok: true, data: { figures: ["
            + "     { figure_id: 'fig_abc', title: 'One', readable: true }] } });"
            + "   return c; };"
            // The note is read AT THE MOMENT the page changes, which is the
            // only way to assert the order rather than the end state.
            + " const realGo = window.PlexoraRouter.go;"
            + " window.PlexoraRouter.go = (href) => {"
            + "   order.push('note:' + (window.sessionStorage.getItem(NOTE) ? 'yes' : 'no'));"
            + "   realGo(href); };"
            + " const asked = [];"
            + " const answers = [];"
            + " FigureDestinationPicker.choose = async (options) => {"
            + "   asked.push(options.count); return answers.shift(); };"
            + " const out = { order, asked };"
            + " const pickExisting = build();"
            + " answers.push({ kind: 'figure', figureId: 'fig_abc' });"
            + " window.sessionStorage.clear(); window.location.href = '';"
            + " return pickExisting.goToCanvas().then(() => {"
            + "   out.href = window.location.href;"
            + "   out.note = JSON.parse(window.sessionStorage.getItem(NOTE) || 'null');"
            // Dismissed: nothing happens, and nothing is left behind for the
            // next page to act on.
            + "   const dismissed = build();"
            + "   answers.push(null);"
            + "   window.sessionStorage.clear(); window.location.href = '';"
            + "   return dismissed.goToCanvas(); }).then(() => {"
            + "   out.dismissedHref = window.location.href;"
            + "   out.dismissedNote = window.sessionStorage.getItem(NOTE);"
            // A new figure is created first and then travelled to.
            + "   const fresh = build();"
            + "   fresh.api.createFigure = async () => { order.push('created');"
            + "     return { ok: true, data: { figure_id: 'fig_new' } }; };"
            + "   answers.push({ kind: 'new' });"
            + "   window.sessionStorage.clear(); window.location.href = '';"
            + "   return fresh.goToCanvas(); }).then(() => {"
            + "   out.newHref = window.location.href;"
            + "   out.newNote = JSON.parse(window.sessionStorage.getItem(NOTE) || 'null');"
            + "   window.PlexoraRouter.go = realGo;"
            + "   return out; }); })();",
            ctx);
        const canvas = await ctx.__canvas;
        // The ticked ones and only those: the strip holds two.
        if (canvas.asked[0] !== 1) {
            problems.push(`the picker was asked about the wrong captures: ${canvas.asked[0]}`);
        }
        if (canvas.order[0] !== "note:yes") {
            problems.push("the page changed before the captures had anywhere to go");
        }
        if (canvas.href !== "/plugins/figure_builder/figure/fig_abc") {
            problems.push(`"Figure Canvas" did not go to the chosen figure: ${canvas.href}`);
        }
        if (canvas.note?.figure_id !== "fig_abc"
                || JSON.stringify(canvas.note?.capture_ids) !== JSON.stringify(["cap_1"])) {
            problems.push(`the adoption note is wrong: ${JSON.stringify(canvas.note)}`);
        }
        // Dismissing is the answer that changes nothing -- which is what lets
        // the × be the only way out and Cancel be absent.
        if (canvas.dismissedHref !== "" || canvas.dismissedNote !== null) {
            problems.push("dismissing the picker still did something: "
                + `${canvas.dismissedHref} / ${canvas.dismissedNote}`);
        }
        // Created BEFORE the navigation, for the reason the old code gave:
        // opening the canvas onto a figure that failed to be made is an empty
        // page and no explanation.
        if (canvas.order[1] !== "created" || canvas.order[2] !== "note:yes") {
            problems.push(`a new figure was not made before the trip: ${canvas.order}`);
        }
        if (canvas.newHref !== "/plugins/figure_builder/figure/fig_new"
                || canvas.newNote?.figure_id !== "fig_new") {
            problems.push(`"Create new figure" did not carry the captures: ${canvas.newHref}`);
        }
        report.canvas = canvas;
    } catch (error) {
        problems.push(`opening the canvas threw: ${error.message}`);
    }

    // A capture becoming a panel of a figure: one commit, whatever it contains,
    // and the source registered in the SAME batch as the panels that use it.
    // Nothing else in the suite runs this, and a figure whose first revision
    // holds panels naming a source that arrives in the second is a figure that
    // cannot be read back.
    try {
        runInContext(
            "globalThis.__adopt = (() => {"
            + " const commits = [];"
            + " const document_ = { revision: 1, sources: {}, panels: {} };"
            + " const state = { figureId: 'fig_abc', document: document_,"
            + "   sourceForDatasource: (ds) => Object.values(document_.sources).find("
            + "     (s) => s.datasource === ds) || null,"
            + "   commit: (operations, mutate) => { commits.push(operations);"
            + "     mutate(document_); return Promise.resolve(true); } };"
            + " const moved = [];"
            + " const api = { adoptPreviews: async (figureId, pairs) => {"
            + "   moved.push({ figureId, pairs }); return { ok: true }; } };"
            + " const entry = (id, ds) => ({ capture_id: id, datasource: ds,"
            + "   source: { kind: 'plexora_project', datasource: ds, display_name: ds,"
            + "             pixel_size: { value: 0.325 } },"
            + "   scene: { source_id: '', viewport: { x: 0, y: 0, w: 10, h: 8 } } });"
            // As the bin hands them over: NEWEST FIRST. So cap_3 is the oldest
            // and has to become the first panel -- a strip reads newest-first
            // because that is where the eye goes, and a figure is a record.
            // Two of the three are from one image and must share a source.
            + " return FigureCaptureBin.adoptInto(state, api,"
            + "   [entry('cap_1', 'demo'), entry('cap_2', 'demo'), entry('cap_3', 'other')])"
            + "   .then((result) => ({ result, commits, moved,"
            + "     sources: Object.keys(document_.sources).length,"
            + "     panels: Object.values(document_.panels).map((p) => ({"
            + "       source: p.source_id, scene: p.scene.source_id,"
            + "       placement: p.placement })) })); })();",
            ctx);
        const adopt = await ctx.__adopt;
        if (adopt.commits.length !== 1) {
            problems.push(`adopting three captures was ${adopt.commits.length} commits`);
        }
        const ops = (adopt.commits[0] || []).map((op) => op.op).join(",");
        // Each source lands in the batch just BEFORE the first panel that
        // names it. A panel that references a source arriving in a later
        // revision is a revision that cannot be read back.
        if (ops !== "add_source,add_panel,add_source,add_panel,add_panel") {
            problems.push(`the adoption batch is in the wrong shape: ${ops}`);
        }
        // One source per image, not one per capture: a second source for one
        // slide is two provenance rows for one thing and two places "this
        // source has changed" has to be answered.
        if (adopt.sources !== 2) {
            problems.push(`three captures from two images made ${adopt.sources} sources`);
        }
        if (adopt.result.panelIds.length !== 3 || adopt.result.failed !== 0) {
            problems.push(`the adoption lost captures: ${JSON.stringify(adopt.result)}`);
        }
        // Every panel's scene is joined to the source it was registered as --
        // the scene was captured before any figure existed, so nothing else
        // ever does this.
        if (adopt.panels.some((panel) => panel.source !== panel.scene)) {
            problems.push("a panel's scene was not joined to the figure's source");
        }
        // Into the tray. A capture that placed itself on a page would make
        // every capture a layout decision.
        if (adopt.panels.some((panel) => panel.placement !== null)) {
            problems.push("an adopted capture placed itself on a page");
        }
        // And the rasters follow, once, for the whole batch -- in the order the
        // captures were taken, which is the order the panels were made in.
        if (adopt.moved.length !== 1 || adopt.moved[0].figureId !== "fig_abc"
                || JSON.stringify(adopt.moved[0].pairs.map((pair) => pair.capture_id))
                   !== JSON.stringify(["cap_3", "cap_2", "cap_1"])) {
            problems.push(`the previews did not follow the panels: ${JSON.stringify(adopt.moved)}`);
        }
        report.adopt = { commits: adopt.commits.length, sources: adopt.sources,
                         panels: adopt.panels.length };
    } catch (error) {
        problems.push(`adopting captures threw: ${error.message}`);
    }

    // A bookmark added to the figure from the Bookmarks dialog: straight onto
    // the page, placed in the SAME commit -- one undo step, not an adoption
    // and then a move.
    try {
        runInContext(
            "globalThis.__placed = (() => {"
            + " const commits = [];"
            + " const document_ = { revision: 1, sources: {}, panels: {} };"
            + " const state = { figureId: 'fig_abc', document: document_,"
            + "   sourceForDatasource: () => null,"
            + "   commit: (operations, mutate) => { commits.push(operations);"
            + "     mutate(document_); return Promise.resolve(true); } };"
            + " const api = { adoptPreviews: async () => ({ ok: true }) };"
            + " const entry = { capture_id: 'cap_b', datasource: 'demo', bookmarked: true,"
            + "   source: { kind: 'plexora_project', datasource: 'demo', display_name: 'demo',"
            + "             pixel_size: null },"
            + "   scene: { source_id: '', viewport: { x: 0, y: 0, w: 10, h: 8 } } };"
            + " const asked = [];"
            + " const place = (panels) => { asked.push(panels.length);"
            + "   return panels.map(() => ({ page_id: 'pg_1', x_mm: 10, y_mm: 12, w_mm: 60, h_mm: 48, z: 3 })); };"
            + " return FigureCaptureBin.adoptInto(state, api, [entry], { place })"
            + "   .then((result) => ({ result, asked, commits: commits.length,"
            + "     placement: Object.values(document_.panels)[0]?.placement || null })); })();",
            ctx);
        const placed = await ctx.__placed;
        if (placed.commits !== 1 || placed.asked.join() !== "1") {
            problems.push(`adding a bookmark to the page was ${placed.commits} commits`);
        }
        if (placed.placement?.page_id !== "pg_1" || placed.placement?.x_mm !== 10) {
            problems.push(`the bookmark did not land on the page: ${JSON.stringify(placed.placement)}`);
        }
        report.adoptPlaced = { commits: placed.commits, placed: Boolean(placed.placement) };
    } catch (error) {
        problems.push(`adding a bookmark to the page threw: ${error.message}`);
    }

    // The destination picker's pure parts. The dialog itself needs a browser,
    // but what it SAYS and the order it offers figures in do not -- and the
    // remembered figure coming first is the whole of what makes the round trip
    // canvas -> viewer -> capture -> canvas one click.
    try {
        runInContext(
            "globalThis.__picker = (() => {"
            + " const figures = [{ figure_id: 'fig_a', title: 'Alpha', readable: true,"
            + "     panel_count: 3, updated_at: '', sources: ['demo'] },"
            + "   { figure_id: 'fig_b', title: 'Beta', readable: true, panel_count: 0,"
            + "     updated_at: '', sources: [] }];"
            + " const api = { thumbnailUrl: (id) => '/thumb/' + id };"
            + " return {"
            + "   titleMany: FigureDestinationPicker.title(3),"
            + "   titleOne: FigureDestinationPicker.title(1),"
            + "   titleNone: FigureDestinationPicker.title(0),"
            + "   ordered: FigureDestinationPicker.order(figures, 'fig_b')"
            + "     .map((f) => f.figure_id),"
            + "   unknownPreferred: FigureDestinationPicker.order(figures, 'fig_zz')"
            + "     .map((f) => f.figure_id),"
            + "   matches: FigureDestinationPicker.matches(figures[0], 'alph'),"
            + "   bySource: FigureDestinationPicker.matches(figures[0], 'demo'),"
            + "   slots: FigureDestinationPicker.slots(3),"
            + "   noSlots: FigureDestinationPicker.slots(0),"
            + "   card: FigureDestinationPicker.card(api, figures[0], true),"
            + "   escaped: FigureDestinationPicker.card(api,"
            + "     { figure_id: 'fig_x', title: '<img src=x onerror=1>', readable: true,"
            + "       panel_count: 1, updated_at: '' }, false) }; })();",
            ctx);
        const picker = ctx.__picker;
        if (picker.titleMany !== "Add 3 panels to…" || picker.titleOne !== "Add 1 panel to…") {
            problems.push(`the picker's title is wrong: ${picker.titleMany} / ${picker.titleOne}`);
        }
        // Nothing waiting is not a question about panels: pressing the button
        // with an empty bin is a request to go to the canvas.
        if (picker.titleNone !== "Open figure") {
            problems.push(`the picker mentions panels when there are none: ${picker.titleNone}`);
        }
        if (JSON.stringify(picker.ordered) !== JSON.stringify(["fig_b", "fig_a"])) {
            problems.push(`the remembered figure is not offered first: ${picker.ordered}`);
        }
        // A remembered figure that has since been deleted must not drop the
        // others: the list is reordered, never filtered.
        if (JSON.stringify(picker.unknownPreferred) !== JSON.stringify(["fig_a", "fig_b"])) {
            problems.push(`a stale remembered figure changed the list: ${picker.unknownPreferred}`);
        }
        if (!picker.matches || !picker.bySource) {
            problems.push("the picker's search does not find figures by name or by image");
        }
        // The card is the button, and it carries the id the click resolves to.
        if (!picker.card.includes('data-figure-id="fig_a"')
                || !picker.card.includes("autofocus")) {
            problems.push(`the picker's card is not a choosable button: ${picker.card}`);
        }
        if (picker.escaped.includes("<img src=x")) {
            problems.push("a figure title is put into the picker unescaped");
        }
        // The row has four places whatever is in it. One card in a four-card
        // grid either stretched across the dialog or left three columns of
        // nothing, and a box that changes width with the contents of a folder
        // puts its close button somewhere new every time it opens.
        const slots = (picker.slots.match(/fb-picker-slot/g) || []).length;
        if (slots !== 3) {
            problems.push(`three empty places in the shortlist drew ${slots} outlines`);
        }
        if (picker.noSlots !== "") {
            problems.push("a full shortlist still draws an empty place");
        }
        report.picker = { ordered: picker.ordered };
    } catch (error) {
        problems.push(`the destination picker threw: ${error.message}`);
    }

    // A figure's thumbnail. Pure arithmetic against a page in MILLIMETRES,
    // which is the sort of thing that is wrong by a factor of 25.4 in a way no
    // screenshot shows -- and until this existed every card in the library and
    // every card in the picker was the same placeholder icon.
    try {
        runInContext(
            "globalThis.__thumb = (() => {"
            + " const panel = (id, x, y, w, h, z) => ({ panel_id: id, render_revision: 2,"
            + "   placement: { page_id: 'pg_1', x_mm: x, y_mm: y, w_mm: w, h_mm: h, z: z } });"
            + " const page = { page_id: 'pg_1', size_mm: { w: 210, h: 297 },"
            + "   background: '#ffffff' };"
            + " const placed = { pages: [page], annotations: {}, panels: {"
            + "   a: panel('pnl_a', 21, 29.7, 42, 29.7, 1),"
            + "   b: { panel_id: 'pnl_b', render_revision: 1, placement: null } } };"
            + " const empty = { pages: [page], annotations: {}, panels: {"
            + "   a: { panel_id: 'pnl_a', render_revision: 1, placement: null },"
            + "   b: { panel_id: 'pnl_b', render_revision: 1, placement: null },"
            + "   c: { panel_id: 'pnl_c', render_revision: 1, placement: null } } };"
            + " const marked = { pages: [page], panels: {}, annotations: {"
            + "   t: { annotation_id: 'an_t', type: 'text', page_id: 'pg_1',"
            + "        geometry: { x_mm: 10, y_mm: 20, w_mm: 30, h_mm: 5, rotation: 0 } },"
            + "   s: { annotation_id: 'an_s', type: 'shape', page_id: 'pg_1',"
            + "        geometry: { x_mm: 50, y_mm: 60, w_mm: 20, h_mm: 10, rotation: 0 } } } };"
            + " return { placed: FigureThumbnail.layout(placed, 'pg_1', 210),"
            + "   marked: FigureThumbnail.layout(marked, 'pg_1', 210),"
            + "   mosaic: FigureThumbnail.layout(empty, 'pg_1', 200),"
            + "   nothing: FigureThumbnail.layout({ pages: [], panels: {} }, null, 210) }; })();",
            ctx);
        const thumb = ctx.__thumb;
        // 210mm asked for at 210px: one pixel per millimetre, so the numbers
        // are readable as the page itself.
        if (thumb.placed.width !== 210 || thumb.placed.height !== 297) {
            problems.push(`the thumbnail is not the page's shape: `
                + `${thumb.placed.width}x${thumb.placed.height}`);
        }
        if (JSON.stringify(thumb.placed.items) !== JSON.stringify([
            { kind: "panel", panel_id: "pnl_a", render_revision: 2,
              x: 21, y: 30, w: 42, h: 30 }])) {
            problems.push(`a placed panel is in the wrong place: `
                + JSON.stringify(thumb.placed.items));
        }
        // Annotations are `type`d and placed by their `geometry`: a text box
        // is a text block where it is, not a 1px shape in the corner.
        if (JSON.stringify(thumb.marked.items) !== JSON.stringify([
            { kind: "text", x: 10, y: 20, w: 30, h: 5 },
            { kind: "shape", x: 50, y: 60, w: 20, h: 10 }])) {
            problems.push(`annotations are drawn as the wrong thing or in the wrong place: `
                + JSON.stringify(thumb.marked.items));
        }
        // Nothing placed: the tray is what the figure consists of, squared up
        // so it does not pretend to be a page.
        if (thumb.mosaic.kind !== "mosaic" || thumb.mosaic.height !== 200
                || thumb.mosaic.items.length !== 3) {
            problems.push(`an unplaced figure did not fall back to a mosaic: `
                + JSON.stringify(thumb.mosaic));
        }
        if (thumb.nothing !== null) {
            problems.push("a document with no pages still produced a layout");
        }
        report.thumbnail = { width: thumb.placed.width, kind: thumb.mosaic.kind };
    } catch (error) {
        problems.push(`the thumbnail layout threw: ${error.message}`);
    }

    // A capture becomes a panel in exactly one place -- FigureCaptureBin, which
    // is where this moved to when the viewer stopped being the only page that
    // does it. Pure, and nothing else in the suite runs it.
    try {
        runInContext(
            "globalThis.__panels = (() => {"
            + " const source = { source_id: 'src_1', pixel_size: { value: 0.325 } };"
            + " const captures = [1, 2, 3].map((n) => ({ id: 'cap_' + n,"
            + "   scene: { source_id: '', viewport: { x: n, y: 0, w: 10, h: 8 } } }));"
            + " const panels = captures.map((c) => FigureCaptureBin.panelFor(c, source));"
            + " return { ids: panels.map((p) => p.panel_id),"
            + "   sources: panels.map((p) => p.scene.source_id),"
            + "   placed: panels.filter((p) => p.placement !== null).length,"
            + "   scalebars: panels.every((p) => p.scalebar.visible === true),"
            + "   uncalibrated: FigureCaptureBin.panelFor(captures[0],"
            + "     { source_id: 'src_2', pixel_size: null }).scalebar.visible }; })();",
            ctx);
        const panels = ctx.__panels;
        if (new Set(panels.ids).size !== 3) {
            problems.push(`captures did not get distinct panel ids: ${panels.ids}`);
        }
        if (panels.sources.some((id) => id !== "src_1")) {
            problems.push("a panel's scene was not joined to the figure's source");
        }
        // Composition is a different sitting from exploration: a capture that
        // placed itself on a page would make every capture a layout decision.
        if (panels.placed !== 0) {
            problems.push("a capture placed itself on a page instead of the tray");
        }
        // A bar drawn from an assumed pixel size looks exactly like one that is
        // right, so an uncalibrated source gets none at all.
        if (!panels.scalebars || panels.uncalibrated !== false) {
            problems.push("scale bars did not follow the source's calibration");
        }
        report.panels = panels;
    } catch (error) {
        problems.push(`panelFor threw: ${error.message}`);
    }

    // Pure arithmetic the canvas and the export both depend on, and which
    // nothing else in the suite ever executes. A label sequence that goes
    // A..Z,BA instead of A..Z,AA is wrong in a way no server test can see.
    try {
        runInContext(
            "globalThis.__math = {"
            + " labels: [0, 1, 25, 26, 27].map((i) => FigureSchema.labelFor(i, 'A')),"
            + " lower: FigureSchema.labelFor(0, 'a'),"
            + " numbered: FigureSchema.labelFor(2, 'A1'),"
            + " noScale: FigureSchema.physicalWidthUm({ pixel_size: null }, { w: 100 }),"
            + " width: FigureSchema.physicalWidthUm({ pixel_size: { value: 0.325 } }, { w: 4000 }),"
            + " bar: FigureSchema.scaleBarLength(1300),"
            + " escaped: FigureSchema.escapeHtml('<img src=x onerror=1>') };",
            ctx);
        const math = ctx.__math;
        if (JSON.stringify(math.labels) !== JSON.stringify(["A", "B", "Z", "AA", "AB"])) {
            problems.push(`panel labels are wrong: ${JSON.stringify(math.labels)}`);
        }
        if (math.lower !== "a" || math.numbered !== "A3") {
            problems.push(`label styles are wrong: ${math.lower} / ${math.numbered}`);
        }
        if (math.noScale !== null) {
            problems.push("an uncalibrated source produced a physical width");
        }
        if (Math.abs(math.width - 1300) > 1e-6) {
            problems.push(`physical width is wrong: ${math.width}`);
        }
        if (math.bar !== 250) {
            problems.push(`scale bar length is wrong: ${math.bar}`);
        }
        if (math.escaped.includes("<")) {
            problems.push("escapeHtml let markup through");
        }
        report.math = math;
    } catch (error) {
        problems.push(`figure arithmetic threw: ${error.message}`);
    }
}

// What revision a save actually carries.
//
// It is read when the request goes out, not when the edit was made, and those
// are different moments: the queue serialises saves, so a commit made while an
// earlier one is still in flight would otherwise send the revision from before
// it -- and be answered with a 409 by a server no other session has touched.
// Placing a text box and pressing Escape is exactly that shape, an add and a
// remove in one breath, which is how this reached a user's console.
//
// Reading it late is only safe because the chain guarantees nothing else can
// have written in between; that is the invariant this pins.
if (!problems.length) {
    try {
        const queue = await runInContext(`(async () => {
            const sent = [];
            const answer = (id, baseRevision) => {
                sent.push(baseRevision);
                return Promise.resolve(
                    { ok: true, status: 200, data: { revision: baseRevision + 1 } });
            };
            const state = new FigureDocumentState({
                figureId: "fig_probe",
                api: { patchFigure: answer, replaceFigure: answer },
            });
            state.document = { revision: 7, annotations: {}, pages: {},
                               panels: {}, sources: {}, settings: {} };

            // Three in one turn, none of them awaited -- the way finishDraw's
            // add and the editor's remove arrive.
            const saves = [
                state.commit([{ op: "one" }], () => {}),
                state.commit([{ op: "two" }], () => {}),
                state.commit([{ op: "three" }], () => {}),
            ];
            const stored = await Promise.all(saves);

            // And undo, which goes out as a whole-document replace and had the
            // same bug: two in a row both carried the revision from before the
            // first.
            const undos = [state.undo(), state.undo()];
            const undone = await Promise.all(undos);

            return { sent: sent, stored: stored, undone: undone,
                     status: state.status, revision: state.revision };
        })()`, ctx);

        // The two undos are pressed before either is sent, so only the second
        // whole-document replace goes out: it holds everything the first
        // would have (FigureDocumentState._replaceWith skips the first).
        const expected = [7, 8, 9, 10];
        if (queue.sent.join(",") !== expected.join(",")) {
            problems.push("queued saves sent the revisions "
                          + `[${queue.sent.join(", ")}], expected `
                          + `[${expected.join(", ")}] -- a save carrying a `
                          + "revision an earlier one has already superseded is "
                          + "the 409 the server has no way to tell from a real "
                          + "conflict");
        }
        if (queue.stored.includes(false) || queue.undone.includes(false)) {
            problems.push("a queued save reported failure against a server that "
                          + "accepted every request");
        }
        if (queue.status !== "saved") {
            problems.push(`the queue settled as "${queue.status}", not "saved"`);
        }
        report.queue = queue;
    } catch (error) {
        problems.push(`the save queue threw: ${error.message}`);
    }
}

report.registered = registered.map((d) => ({
    name: d.name, ownsCellLayer: d.ownsCellLayer, hooks: Object.keys(d),
}));
report.controller = ctx.__built || null;
report.requests = requestedByLoading;
report.allRequests = requests;
report.problems = problems;

console.error(JSON.stringify(report, null, 2));
process.exit(problems.length ? 1 : 0);
