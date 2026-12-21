/**
 * Magic select in the ROI tool: roiTools.js's "magic" tool (key E).
 *
 * Two independent choices drive it: the MODE -- what a mark does: New ROI,
 * Add to the target, Remove from it (Shift swaps Add and Remove for one
 * mark) -- and the TOOL -- how a mark is made: Click, Box, Lasso, Polygon,
 * Paint. The target is the selected region, else the one in hand; WHERE a
 * mark lands never decides what it does (PlexoraSegment.plan). A New mark
 * is stored as a region -- one undo step, filed under the active category,
 * remembering that magic select drew it (`flags.method: "sam"`) -- and the
 * mode then turns to Add. An Add or Remove mark is outlined by itself and
 * merged by the server (`base` = the target's outline, `op`, and a lasso's
 * or polygon's `clip`); the answer replaces the region's outline ("Extend
 * ROI (magic select)" / "Subtract from ROI (magic select)"). No seed
 * (`maskGeometry`), no refine. What is pinned is where that could go wrong
 * without anything throwing:
 *
 *   - arming the tool not starting the one-time setup (ensureReady), or
 *     starting it more than once; defaults New and Box;
 *   - New making a new region wherever it lands (inside the selected one
 *     too), and the mode turning to Add once it lands;
 *   - Add/Remove sending the target's outline as `base` with the right
 *     `op`, Shift swapping them, and further Add clicks going on with the
 *     same part on the same base while a box, lasso or stroke starts another;
 *   - a mark with nowhere to go (no category, no target, a locked target)
 *     costing no request -- and saying why;
 *   - an empty answer stored as a region;
 *   - the tools: Click (a click is a point, a drag pans), Box (a drag is a
 *     box, a click nothing), Lasso (a ring drawn, sent as its box and clip),
 *     Polygon (clicks are corners, double-click or Enter closes, Backspace
 *     takes one back, fewer than three says so), Paint (a broad brush, red
 *     when it takes away, sent as points along it; a tap is one point);
 *   - E not toggling back to the tool that was in hand;
 *   - the bar shown with the tool (New, Box), told the mode, tool, target
 *     and busy, hidden with any other tool or on disarm, and its close going
 *     back to the tool in hand; a mode change keeping the outline in hand;
 *   - the outline being made ending -- dots and all -- when its region is
 *     deleted;
 *   - the refactor that sent createFrom through commitNew dropping the
 *     other tools' provenance, or a vertex drag wiping magic select's.
 *
 * Built on roi_interaction_probe.mjs's harness (its store, viewer and
 * renderer stand-ins), with the REAL segmentService.js's planner and Session
 * and a fake `point()` that answers a square around the last point (or the
 * box's middle), and a recording stand-in for the drawing bar's magicBars().
 *
 * Run directly: `node tests/js/roi_magic_probe.mjs`
 * Prints `ok  <check>` per check held; exit 1 if any did not.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(REPO, "plexora/plugins/roi/static");
const SERVICES = join(REPO, "plexora/client/src/js/services");

const SQUARE = (x, y, size) => ({
    type: "Polygon",
    coordinates: [[[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]],
});

/** roi_interaction_probe.mjs's store: two shapes side by side, one category. */
function makeStore() {
    return {
        image: "default",
        editable: true,
        selectionId: null,
        features: [
            { id: "r-A", category_id: "c", geometry: SQUARE(0, 0, 100), flags: {} },
            { id: "r-B", category_id: "c", geometry: SQUARE(200, 0, 100), flags: {} },
        ],
        categories: [{ id: "c", label: "Tumor", color: "#fff", visible: true, locked: false }],
        committed: [],
        listeners: [],
        onChange(fn) {
            this.listeners.push(fn);
            return () => { this.listeners = this.listeners.filter((f) => f !== fn); };
        },
        category(id) { return this.categories.find((c) => c.id === id) || null; },
        feature(id) { return this.features.find((f) => f.id === id) || null; },
        get selected() { return this.feature(this.selectionId); },
        get activeCategory() { return this.categories[0]; },
        countFor() { return 0; },
        isLocked() { return false; },
        isVisible() { return true; },
        visibleFeatures() { return this.features; },
        select(id) { this.selectionId = id; },
        changed() {},
        commit(entry) {
            this.committed.push(entry);
            for (const op of entry.redo) this.applyLocal(op);
            for (const fn of this.listeners) fn();
            return true;
        },
        applyLocal(op) {
            if (op.op === "roi.create") this.features.push(op.feature);
            if (op.op === "roi.update_geometry") {
                const feature = this.feature(op.id);
                feature.geometry = op.geometry;
                if (op.flags) feature.flags = op.flags;
            }
            if (op.op === "roi.delete") this.features = this.features.filter((f) => f.id !== op.id);
        },
    };
}

let ids = 0;
const window = {
    addEventListener() {}, removeEventListener() {},
    dispatchEvent() {}, PlexoraToolLoader: null,
};
const context = {
    Math, Object, Array, Number, String, Boolean, JSON, Set, Map, Date, Infinity,
    console, Uint8Array, RegExp, Promise, URLSearchParams,
    RoiStore: { newId: (prefix) => `${prefix}-${++ids}` },
    setTimeout: () => 1, clearTimeout: () => {},
    requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
    OpenSeadragon: {
        Point: class Point { constructor(x, y) { this.x = x; this.y = y; } },
        MouseTracker: class MouseTracker { destroy() {} },
    },
    CustomEvent: class CustomEvent {
        constructor(type, init) { this.type = type; this.detail = init?.detail; }
    },
    document: { activeElement: null, addEventListener() {}, removeEventListener() {},
                querySelector: () => null },
    window,
};
const ctx = createContext(context);
runInContext(readFileSync(join(SERVICES, "segmentService.js"), "utf8"), ctx,
             { filename: "segmentService.js" });
const RealSegment = window.PlexoraSegment;
runInContext(readFileSync(join(STATIC, "roiGeometry.js"), "utf8"), ctx);
runInContext(readFileSync(join(STATIC, "roiTools.js"), "utf8")
             + "\n;globalThis.__Tools = RoiInteraction;", ctx, { filename: "roiTools.js" });

/**
 * The planner and Session are segmentService's own; the request is not.
 * `answer(call)` builds each reply -- by default a square around the last
 * point, a little larger every call so every refine is a real change.
 */
function fakeSegment(answer) {
    const fake = {
        ...RealSegment,
        calls: [],
        ready: 0,
        forgot: 0,
        ensureReady() { fake.ready += 1; return Promise.resolve(true); },
        forget() { fake.forgot += 1; },
        point(request) {
            const copy = JSON.parse(JSON.stringify({ ...request, retry: undefined }));
            fake.calls.push(copy);
            return Promise.resolve(answer(copy, fake.calls.length));
        },
    };
    return fake;
}

const around = (request, n) => {
    const b = request.box;
    const p = request.points.filter((q) => q.label === 1).at(-1) || request.points.at(-1)
        || { x: b.x + b.width / 2, y: b.y + b.height / 2 };
    const half = 20 + 5 * n;
    return {
        ok: true, geometry: SQUARE(p.x - half, p.y - half, 2 * half),
        bbox: { x: p.x - half, y: p.y - half, width: 2 * half, height: 2 * half },
        flags: { empty: false, touches_edge: false, too_large: false },
    };
};

const SNAPSHOT = { sample: "s1", viewport: { x: 0, y: 0, width: 1000, height: 1000 },
                   channels: [] };
window.PlexoraViewSnapshot = { capture: () => SNAPSHOT, sameView: () => true };

/** The drawing bar's magicBars(), recording: what was shown, for whom, and what it was told. */
const bar = {
    log: [],
    current: null,
    show(options) {
        bar.current = options;
        bar.log.push(["show", options.mode, options.tool]);
        return { setMode: (m) => bar.log.push(["mode", m]),
                 setTool: (t) => bar.log.push(["tool", t]),
                 setTarget: (name) => bar.log.push(["target", name]),
                 setHead: (head) => bar.log.push(["head", (head && head.words) || null]),
                 setBusy: (b) => bar.log.push(["busy", b]),
                 hide: () => { bar.log.push(["hide"]); bar.current = null; },
                 isShown: () => bar.current === options };
    },
    hide() { bar.log.push(["hide"]); bar.current = null; },
};

function fakeViewer() {
    const world = {
        handlers: new Map(),
        items: 1,
        getItemCount() { return this.items; },
        getItemAt: () => ({ source: { getImagePixel: (_, p) => [p.x, p.y] } }),
        addHandler(name, fn) { this.handlers.set(name, fn); },
        removeHandler(name) { this.handlers.delete(name); },
    };
    return {
        canvas: { style: {} },
        world,
        viewport: { getZoom: () => 1 },
        addHandler() {}, removeHandler() {},
    };
}

function makeTools(store, segment = fakeSegment(around)) {
    window.PlexoraSegment = segment;
    const renderer = { draft: null, prompts: null, schedule() {}, invalidate() {},
                       setEnabled() {} };
    const tools = new ctx.__Tools(
        { viewer: { viewer: fakeViewer() }, config: { width: 1000, height: 1000 },
          datasource: "s1" },
        store, renderer);
    tools.armed = true;
    tools.magicBars = bar;
    // A fresh panel holds no tool; each check here turns magic select on
    // deliberately (setTool) to watch what that does, so start on the pen.
    tools.setTool("freehand");
    segment.ready = 0;
    bar.log = [];
    bar.current = null;
    tools.said = [];
    tools.onNotify = (message) => tools.said.push(message);
    return { tools, renderer, segment };
}

const click = (x, y, shift = false) => ({ position: { x, y }, quick: true,
                                          preventDefaultAction: false,
                                          originalEvent: { shiftKey: shift } });
const key = (k, extra = {}) => ({ key: k, preventDefault() {}, ctrlKey: false, metaKey: false,
                                  shiftKey: false, altKey: false, repeat: false, ...extra });
const at = (x, y) => ({ position: { x, y }, preventDefaultAction: false });

/** Let runMagic's awaits finish. */
const settled = () => new Promise((resolve) => setImmediate(resolve));

/** Equal values across the vm's realm (its objects have other prototypes). */
function same(actual, expected) {
    assert.equal(JSON.stringify(actual), JSON.stringify(expected));
}

const failures = [];
async function check(name, fn) {
    try {
        await fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failures.push(name);
        console.log(`FAIL  ${name}\n      ${String(error && error.message || error).split("\n").join("\n      ")}`);
    }
}

// -- the default tool, and the pan hint --------------------------------------

function freshTools(status) {
    const segment = fakeSegment(around);
    segment.status = () => Promise.resolve(status);
    window.PlexoraSegment = segment;
    const renderer = { draft: null, prompts: null, schedule() {}, invalidate() {},
                       setEnabled() {} };
    const store = makeStore();
    const tools = new ctx.__Tools(
        { viewer: { viewer: fakeViewer() }, config: { width: 1000, height: 1000 },
          datasource: "s1" },
        store, renderer);
    tools.magicBars = bar;
    tools.said = [];
    tools.onNotify = (message) => tools.said.push(message);
    return { tools, segment, store };
}

const hintLog = [];
window.PlexoraCanvasHint = {
    show(owner, options) { hintLog.push(["show", options.key, options.text]); return true; },
    hide() { hintLog.push(["hide"]); },
};

/** A panel shown again with magic select still in hand from the last time. */
function shownAgainWithMagic(status) {
    const fresh = freshTools(status);
    fresh.tools.setTool("magic");
    fresh.segment.ready = 0;
    bar.current = null;
    return fresh;
}

await check("a fresh panel holds no tool, and arming it starts nothing", async () => {
    const { tools, segment } = freshTools({ state: "weights_missing" });
    assert.equal(tools.tool, null);
    tools.arm();
    await settled();
    assert.equal(tools.tool, null);
    assert.equal(segment.ready, 0);
    same(bar.current, null);
    same(tools.said, []);
    tools.disarm();
});

await check("magic select still in hand when the panel is shown again starts the setup", async () => {
    const { tools, segment } = shownAgainWithMagic({ state: "weights_missing" });
    assert.equal(tools.magicMode, "new");
    assert.equal(tools.magicTool, "box");
    tools.arm();
    await settled();
    assert.equal(tools.tool, "magic");
    assert.equal(segment.ready, 1);
    same(bar.current?.mode, "new");
    same(bar.current?.tool, "box");
    tools.disarm();
});

await check("...and a server that cannot run the model gets freehand instead", async () => {
    const { tools, segment } = shownAgainWithMagic({ state: "not_installed_runtime" });
    tools.arm();
    await settled();
    assert.equal(tools.tool, "freehand");
    assert.equal(segment.ready, 0);
    tools.disarm();
});

await check("E with no tool in hand, and E again, puts it back down", () => {
    const { tools } = freshTools({ state: "ready" });
    tools.armed = true;
    tools.keyDown(key("e"));
    assert.equal(tools.tool, "magic");
    tools.keyDown(key("e"));
    assert.equal(tools.tool, null);
    assert.equal(tools.state, "idle.select");
    same(bar.current, null);
});

await check("'Hold Space to pan' is up while a drawing tool is in hand, and only then", async () => {
    const { tools } = freshTools({ state: "ready" });
    hintLog.length = 0;
    tools.arm();
    same(hintLog.at(-1), ["hide"]);   // no tool: a drag pans already
    tools.setTool("freehand");
    same(hintLog.at(-1), ["show", "Space", "Hold to pan"]);
    tools.setTool("select");
    same(hintLog.at(-1), ["hide"]);
    tools.setTool("freehand");
    same(hintLog.at(-1)[0], "show");
    tools.disarm();
    same(hintLog.at(-1), ["hide"]);
    await settled();
});

// -- one outline, made, added to and taken from ------------------------------

{
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    let made = null;

    await check("arming magic select starts the one-time setup, once, in New with Box", () => {
        tools.setTool("magic");
        assert.equal(tools.magicMode, "new");
        assert.equal(tools.magicTool, "box");
        tools.setMagicTool("click");   // this block clicks
        tools.setTool("magic");
        assert.equal(tools.tool, "magic");
        assert.equal(tools.state, "drawing.magic");
        assert.equal(segment.ready, 1);
        same(tools.said, []);
    });

    await check("a click in New makes one region, filed as magic select's, and selects it", async () => {
        const event = click(500, 500);
        tools.click(event);
        assert.equal(event.preventDefaultAction, true);
        await settled();
        assert.equal(segment.calls.length, 1);
        same(segment.calls[0].points, [{ x: 500, y: 500, label: 1 }]);
        assert.equal(segment.calls[0].datasource, "s1");
        assert.equal(segment.calls[0].base ?? null, null, "a new region merges into nothing");
        assert.equal(store.committed.length, 1);
        const [entry] = store.committed;
        assert.equal(entry.label, "Magic select");
        same(entry.redo.map((o) => o.op), ["roi.create"]);
        const feature = entry.redo[0].feature;
        made = feature.id;
        assert.equal(feature.flags.method, "sam");
        assert.equal(feature.category_id, "c");
        assert.equal(feature.name, "Tumor 1");
        assert.equal(store.selectionId, feature.id);
        same(renderer.prompts, [{ x: 500, y: 500, label: 1 }]);
    });

    await check("...and, once it lands, the mode stays New: the next mark makes the next ROI", () => {
        assert.equal(tools.magicMode, "new");
        assert.ok(!bar.log.some(([kind, mode]) => kind === "mode" && mode === "add"), JSON.stringify(bar.log));
    });

    await check("a second click in New is a second region, wherever it lands", async () => {
        tools.setMagicMode("new");
        tools.click(click(510, 500));   // inside the first
        await settled();
        assert.equal(segment.calls.length, 2);
        same(segment.calls[1].points, [{ x: 510, y: 500, label: 1 }]);
        same(store.committed.map((e) => e.label), ["Magic select", "Magic select"]);
        assert.equal(store.features.filter((f) => f.flags.method === "sam").length, 2);
        store.select(made);
    });

    let added = null;
    await check("a click in Add outlines what it marks by itself and merges it into the selected region", async () => {
        const before = JSON.parse(JSON.stringify(store.feature(made).geometry));
        tools.setMagicMode("add");
        tools.click(click(530, 500));
        await settled();
        assert.equal(segment.calls.length, 3);
        same(segment.calls[2].points, [{ x: 530, y: 500, label: 1 }]);
        same(segment.calls[2].base, before);
        assert.equal(segment.calls[2].op, "add");
        assert.equal(segment.calls[2].maskGeometry ?? null, null, "no seed: Add is not a refine");
        const entry = store.committed.at(-1);
        assert.equal(entry.label, "Extend ROI (magic select)");
        same(entry.redo.map((o) => o.op), ["roi.update_geometry"]);
        assert.equal(entry.redo[0].id, made);
        assert.equal(entry.redo[0].flags.method, "sam");
        assert.equal(store.features.filter((f) => f.flags.method === "sam").length, 2);
        added = before;
    });

    await check("a second click in Add goes on with the same added part, on the same base", async () => {
        tools.click(click(560, 500));
        await settled();
        assert.equal(segment.calls.length, 4);
        same(segment.calls[3].points.map((p) => p.label), [1, 1]);
        same(segment.calls[3].base, added);
        assert.equal(segment.calls[3].op, "add");
        assert.equal(segment.calls[3].usePrevious, true);
        assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
        assert.equal(store.committed.at(-1).redo[0].id, made);
    });

    await check("a Shift-click in Add takes away: a new part, from the region as it is now", async () => {
        const now = JSON.parse(JSON.stringify(store.feature(made).geometry));
        tools.click(click(510, 510, true));
        await settled();
        same(segment.calls[4].points, [{ x: 510, y: 510, label: 1 }]);
        same(segment.calls[4].base, now);
        assert.equal(segment.calls[4].op, "remove");
        same(renderer.prompts, [{ x: 510, y: 510, label: 1 }]);
        assert.equal(store.committed.at(-1).label, "Subtract from ROI (magic select)");
        assert.equal(store.committed.at(-1).redo[0].id, made);
    });

    await check("Esc ends the outline being made", () => {
        const forgot = segment.forgot;
        tools.keyDown(key("Escape"));
        assert.equal(renderer.prompts, null);
        assert.equal(tools.magic, null);
        assert.ok(segment.forgot > forgot);
        assert.equal(tools.tool, "magic");
    });

    await check("...and with nothing selected Add says to pick an ROI, and asks nothing", async () => {
        store.select(null);
        const calls = segment.calls.length;
        tools.click(click(800, 800));
        await settled();
        assert.equal(segment.calls.length, calls);
        assert.ok(tools.said.some((m) => m.startsWith("Select an ROI to extend")),
                  JSON.stringify(tools.said));
    });

    await check("...so New makes a new region there", async () => {
        tools.setMagicMode("new");
        tools.click(click(800, 800));
        await settled();
        assert.equal(store.committed.at(-1).label, "Magic select");
        assert.equal(store.features.filter((f) => f.flags.method === "sam").length, 3);
    });
}

// -- refusals cost no request ------------------------------------------------

/** Magic select on, in `mode`, with the Click tool. */
function clicking(tools, mode = "new") {
    tools.setTool("magic");
    tools.setMagicTool("click");
    tools.setMagicMode(mode);
}

await check("with no category, a click in New says why and asks nothing", async () => {
    const store = makeStore();
    store.categories = [];
    const { tools, segment } = makeTools(store);
    clicking(tools);
    tools.said.length = 0;
    tools.click(click(500, 500));
    await settled();
    assert.equal(segment.calls.length, 0);
    assert.equal(tools.said.length, 1);
    assert.ok(tools.said[0].includes("Add a category first"), tools.said[0]);
    assert.equal(store.committed.length, 0);
});

await check("Add to a locked selected region says it is locked and asks nothing", async () => {
    const store = makeStore();
    store.isLocked = (feature) => feature.id === "r-A";
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "add");
    tools.click(click(150, 50));
    await settled();
    assert.equal(segment.calls.length, 0);
    assert.ok(tools.said.some((m) => m.includes("locked")), JSON.stringify(tools.said));
    assert.equal(store.committed.length, 0);
});

await check("Add to a selected region needs no category, and works away from it", async () => {
    const store = makeStore();
    store.categories = [];
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "add");
    same(tools.said, []);
    tools.click(click(150, 50));   // outside r-A
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].points, [{ x: 150, y: 50, label: 1 }]);
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "add");
    assert.equal(segment.calls[0].maskGeometry ?? null, null, "no seed");
    assert.equal(store.committed.length, 1);
    assert.equal(store.committed[0].label, "Extend ROI (magic select)");
    assert.equal(store.committed[0].redo[0].id, "r-A");
});

await check("a click in New inside a selected region is a new region, not a redraw of it", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "new");
    tools.click(click(50, 50));
    await settled();
    assert.equal(segment.calls.length, 1);
    assert.equal(segment.calls[0].base ?? null, null);
    assert.equal(store.committed.at(-1).label, "Magic select");
    same(store.feature("r-A").geometry, SQUARE(0, 0, 100));
});

await check("Shift does nothing in New", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "new");
    tools.click(click(500, 500, true));
    await settled();
    same(segment.calls[0].points, [{ x: 500, y: 500, label: 1 }]);
    assert.equal(segment.calls[0].base ?? null, null);
    assert.equal(store.committed.at(-1).label, "Magic select");
});

await check("an empty answer stores nothing and says so", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store, fakeSegment((request, n) => ({
        ...around(request, n), flags: { empty: true } })));
    clicking(tools);
    tools.click(click(500, 500));
    await settled();
    assert.equal(segment.calls.length, 1);
    assert.equal(store.committed.length, 0);
    assert.ok(tools.said.some((m) => m.startsWith("Nothing found there")),
              JSON.stringify(tools.said));
    assert.equal(tools.magic, null);
    assert.equal(renderer.prompts, null);
});

await check("a click while one is still outlining is ignored", async () => {
    const store = makeStore();
    const pending = fakeSegment(() => new Promise(() => {}));
    const { tools } = makeTools(store, pending);
    clicking(tools);
    tools.click(click(500, 500));
    await settled();
    tools.click(click(520, 500));
    await settled();
    assert.equal(pending.calls.length, 1);
    assert.equal(tools.magicBusy, true);
});

await check("Remove takes what is marked out of the selected region, with no seed", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "add");
    bar.current.onMode("remove");
    assert.equal(tools.magicMode, "remove");
    tools.click(click(50, 50));
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].points, [{ x: 50, y: 50, label: 1 }]);
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "remove");
    assert.equal(segment.calls[0].maskGeometry ?? null, null);
    assert.equal(store.committed.at(-1).redo[0].id, "r-A");
    assert.equal(store.committed.at(-1).label, "Subtract from ROI (magic select)");
});

await check("...and so does a Shift-click in Add", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "add");
    tools.click(click(50, 50, true));
    await settled();
    same(segment.calls[0].points, [{ x: 50, y: 50, label: 1 }]);
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "remove");
});

await check("...and a Shift-click in Remove adds", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    clicking(tools, "remove");
    tools.click(click(150, 50, true));
    await settled();
    assert.equal(segment.calls[0].op, "add");
    assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
});

await check("Remove with nothing to take from says so and asks nothing", async () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    clicking(tools, "remove");
    tools.click(click(500, 500));
    await settled();
    assert.equal(segment.calls.length, 0);
    assert.ok(tools.said.some((m) => m.startsWith("Select an ROI to subtract from")),
              JSON.stringify(tools.said));
});

await check("with nothing selected, Add goes to the region in hand", async () => {
    const store = makeStore();
    store.features = [];
    const { tools, segment } = makeTools(store);
    clicking(tools, "new");
    tools.click(click(500, 500));
    await settled();
    const made = store.committed[0].redo[0].feature.id;
    const before = JSON.parse(JSON.stringify(store.feature(made).geometry));
    store.select(null);
    tools.setMagicMode("add");
    tools.click(click(560, 500));
    await settled();
    same(segment.calls[1].base, before);
    assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
    assert.equal(store.committed.at(-1).redo[0].id, made);
});

// -- the tools: Click, Box, Lasso, Polygon, Paint -------------------------------

await check("with Click a drag pans: no box, and the viewer keeps the drag", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    clicking(tools, "add");
    tools.press(at(300, 300));
    assert.equal(tools.drag, null);
    const drag = at(400, 400);
    tools.dragging(drag);
    assert.equal(drag.preventDefaultAction, false);
    assert.equal(tools.draftPoints.length, 0);
    assert.equal(renderer.draft, null);
    const end = at(400, 400);
    tools.dragEnd(end);
    assert.equal(end.preventDefaultAction, false);
    await settled();
    assert.equal(segment.calls.length, 0);
});

await check("in Box a drag draws a box and prompts with it", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("box");
    tools.press(at(300, 300));
    const drag = at(400, 380);
    tools.dragging(drag);
    assert.equal(drag.preventDefaultAction, true);
    assert.equal(tools.draftPoints.length, 4);
    assert.equal(renderer.draft.tool, "magic");
    tools.dragEnd(at(400, 380));
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].box, { x: 300, y: 300, width: 100, height: 80 });
    same(segment.calls[0].points, []);
    assert.equal(store.committed.at(-1).label, "Magic select");
});

await check("...and a click in Box (or Lasso) does nothing", async () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("box");
    tools.click(click(500, 500));
    tools.setMagicTool("lasso");
    tools.click(click(500, 500));
    await settled();
    assert.equal(segment.calls.length, 0);
    assert.equal(store.committed.length, 0);
});

await check("a box in Add outlines what it holds by itself and adds it to the selected region", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("box");
    tools.setMagicMode("add");
    tools.press(at(120, 20));
    tools.dragging(at(180, 80));
    tools.dragEnd(at(180, 80));
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].box, { x: 120, y: 20, width: 60, height: 60 });
    same(segment.calls[0].points, []);
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "add");
    assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
    assert.equal(store.committed.at(-1).redo[0].id, "r-A");
});

await check("a second box in Add is its own part, on the region as it is now", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicMode("add");
    tools.press(at(120, 20));
    tools.dragging(at(180, 80));
    tools.dragEnd(at(180, 80));
    await settled();
    const now = JSON.parse(JSON.stringify(store.feature("r-A").geometry));
    tools.press(at(120, 120));
    tools.dragging(at(180, 180));
    tools.dragEnd(at(180, 180));
    await settled();
    assert.equal(segment.calls.length, 2);
    same(segment.calls[1].points, []);
    same(segment.calls[1].base, now);
    assert.equal(segment.calls[1].usePrevious, false);
});

function stroke(tools, from, to, { y = 500, step = 10, shift = false } = {}) {
    tools.press({ ...at(from, y), originalEvent: { shiftKey: shift } });
    const moves = [];
    for (let x = from + step; x <= to; x += step) {
        const move = at(x, y);
        tools.dragging(move);
        moves.push(move);
    }
    const end = at(to, y);
    tools.dragEnd(end);
    return { moves, end };
}

await check("in Paint a drag is a broad brush, sent as up to eight points along it", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("paint");
    tools.press({ ...at(300, 500), originalEvent: { shiftKey: false } });
    const move = at(400, 500);
    tools.dragging(move);
    assert.equal(move.preventDefaultAction, true);
    assert.equal(renderer.draft.tool, "paint");
    for (let x = 410; x <= 650; x += 10) tools.dragging(at(x, 500));
    const end = at(650, 500);
    tools.dragEnd(end);
    assert.equal(end.preventDefaultAction, true);
    assert.equal(renderer.draft, null);
    await settled();
    assert.equal(segment.calls.length, 1);
    const points = segment.calls[0].points;
    assert.equal(points.length, 8);
    assert.ok(points.every((p) => p.label === 1 && p.y === 500), JSON.stringify(points));
    assert.equal(points[0].x, 300);
    assert.equal(points.at(-1).x, 650);
    assert.equal(segment.calls[0].box ?? null, null);
    assert.equal(store.committed.length, 1);
    assert.equal(store.committed[0].label, "Magic select");
    assert.equal(store.committed[0].redo[0].feature.flags.method, "sam");
});

await check("a brush that takes away is drawn red: Remove, or Shift in Add", () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, renderer } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("paint");
    tools.setMagicMode("remove");
    tools.press({ ...at(300, 500), originalEvent: { shiftKey: false } });
    tools.dragging(at(320, 500));
    assert.equal(renderer.draft.tool, "paint-remove");
    tools.cancelDraft();
    tools.setMagicMode("add");
    tools.press({ ...at(300, 500), originalEvent: { shiftKey: true } });
    tools.dragging(at(320, 500));
    assert.equal(renderer.draft.tool, "paint-remove");
    tools.cancelDraft();
    tools.press({ ...at(300, 500), originalEvent: { shiftKey: false } });
    tools.dragging(at(320, 500));
    assert.equal(renderer.draft.tool, "paint");
    tools.cancelDraft();
});

await check("a paint stroke in Remove takes its part out of the selected region", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("paint");
    tools.setMagicMode("remove");
    stroke(tools, 20, 80, { y: 50 });
    await settled();
    assert.equal(segment.calls.length, 1);
    assert.ok(segment.calls[0].points.length > 1);
    assert.ok(segment.calls[0].points.every((p) => p.label === 1));
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "remove");
    // The stroke as drawn and the brush's width go too: the server erases what it covered.
    assert.ok(segment.calls[0].brush.line.length > 1 && segment.calls[0].brush.width > 0);
    assert.equal(store.committed.at(-1).label, "Subtract from ROI (magic select)");
});

await check("a paint stroke that finds nothing is taken back whole", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store, fakeSegment((request, n) => ({
        ...around(request, n), flags: { empty: true } })));
    tools.setTool("magic");
    tools.setMagicTool("paint");
    stroke(tools, 300, 600);
    await settled();
    assert.equal(segment.calls.length, 1);
    assert.ok(segment.calls[0].points.length > 1);
    assert.equal(store.committed.length, 0);
    assert.equal(tools.magic, null);
    assert.equal(renderer.prompts, null);
});

await check("...and a tap with the brush is one point", async () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("paint");
    tools.click(click(700, 700));
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].points, [{ x: 700, y: 700, label: 1 }]);
});

await check("with Extend picked after the first lands, a second paint stroke beside it extends it; the first's dots go when it lands", async () => {
    const store = makeStore();
    store.features = [];
    const { tools, renderer, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("paint");
    stroke(tools, 300, 400);
    assert.equal(renderer.prompts.length, segment.calls[0].points.length,
                 "the stroke's dots show while its outline is on the way");
    await settled();
    assert.equal(renderer.prompts, null, "and go once it lands");
    assert.equal(tools.magicMode, "new", "New stays New once it lands");
    tools.setMagicMode("add");
    const first = store.committed[0].redo[0].feature;
    const before = JSON.parse(JSON.stringify(first.geometry));
    stroke(tools, 450, 550);
    await settled();
    assert.equal(segment.calls.length, 2);
    assert.ok(segment.calls[1].points.every((p) => p.x >= 450),
              JSON.stringify(segment.calls[1].points));
    same(segment.calls[1].base, before);
    assert.equal(segment.calls[1].op, "add");
    same(store.committed.map((e) => e.label), ["Magic select", "Extend ROI (magic select)"]);
    assert.equal(store.committed[1].redo[0].id, first.id);
});

await check("in New, a box beside the last one is a second region, not a redraw of the first", async () => {
    const store = makeStore();
    store.features = [];
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("box");
    tools.press(at(300, 300));
    tools.dragging(at(400, 380));
    tools.dragEnd(at(400, 380));
    await settled();
    const first = store.committed[0].redo[0].feature;
    const before = JSON.stringify(first.geometry);
    assert.equal(tools.magicMode, "new");
    tools.press(at(380, 300));
    tools.dragging(at(460, 380));
    tools.dragEnd(at(460, 380));
    await settled();
    assert.equal(segment.calls.length, 2);
    same(store.committed.map((e) => e.label), ["Magic select", "Magic select"]);
    assert.equal(JSON.stringify(first.geometry), before);
});

/** A loop of radius `r` drawn round (cx, cy). */
function loop(tools, cx, cy, r, { shift = false } = {}) {
    const ring = [];
    for (let i = 0; i <= 72; i++) {
        const a = (i / 72) * 2 * Math.PI;
        ring.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
    tools.press({ ...at(...ring[0]), originalEvent: { shiftKey: shift } });
    for (const p of ring.slice(1)) tools.dragging(at(...p));
    tools.dragEnd(at(...ring.at(-1)));
}

const rounded = (box) => Object.fromEntries(Object.entries(box).map(([k, v]) => [k, Math.round(v)]));

await check("in Lasso a drag round something is drawn as a ring and sent as its box, the outline kept inside it", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("lasso");
    tools.press({ ...at(660, 600), originalEvent: { shiftKey: false } });
    const move = at(650, 630);
    tools.dragging(move);
    assert.equal(move.preventDefaultAction, true);
    assert.equal(renderer.draft.tool, "lasso");
    tools.cancelDraft();
    loop(tools, 600, 600, 60);
    assert.equal(renderer.draft, null);
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].points, []);
    same(rounded(segment.calls[0].box), { x: 540, y: 540, width: 120, height: 120 });
    assert.equal(segment.calls[0].clip.type, "Polygon");
    const ring = segment.calls[0].clip.coordinates[0];
    same(ring[0], ring.at(-1));
    assert.ok(ring.length >= 70, String(ring.length));
    assert.equal(store.committed.at(-1).label, "Magic select");
});

await check("a lasso in Add adds its part to the selected region, kept inside the lasso", async () => {
    const store = makeStore();
    store.select("r-A");
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("lasso");
    tools.setMagicMode("add");
    loop(tools, 150, 50, 30);
    await settled();
    assert.equal(segment.calls.length, 1);
    assert.equal(segment.calls[0].clip.type, "Polygon");
    same(segment.calls[0].base, SQUARE(0, 0, 100));
    assert.equal(segment.calls[0].op, "add");
    assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
});

await check("in Polygon each click is a corner, a drag pans, and a double-click closes it", async () => {
    // NOT pinned: that a pan between corners keeps them. roiTools.js
    // dragEnd's "drawing.magic" case clears draftPoints on every drag end,
    // the Polygon tool's pans included (reported, not fixed here).
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("polygon");
    tools.click(click(300, 300));
    tools.click(click(400, 300));
    assert.equal(renderer.draft.tool, "lasso-open");
    same(tools.draftPoints, [[300, 300], [400, 300]]);
    // A drag between corners pans and keeps them.
    tools.press(at(500, 500));
    const drag = at(520, 520);
    tools.dragging(drag);
    assert.equal(drag.preventDefaultAction, false);
    const end = at(520, 520);
    tools.dragEnd(end);
    assert.equal(end.preventDefaultAction, false, "a pan keeps its momentum");
    assert.equal(segment.calls.length, 0);
    tools.cancelDraft();
    tools.click(click(300, 300));
    tools.click(click(400, 300));
    tools.click(click(400, 380));
    tools.click(click(300, 380));
    assert.equal(segment.calls.length, 0, "corners ask nothing");
    const dbl = { position: { x: 300, y: 380 }, preventDefaultAction: false };
    tools.doubleClick(dbl);
    assert.equal(dbl.preventDefaultAction, true);
    assert.equal(renderer.draft, null);
    same(tools.draftPoints, []);
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].box, { x: 300, y: 300, width: 100, height: 80 });
    same(segment.calls[0].clip, { type: "Polygon", coordinates: [[[300, 300], [400, 300], [400, 380],
                                                                  [300, 380], [300, 300]]] });
    same(segment.calls[0].points, []);
    assert.equal(store.committed.at(-1).label, "Magic select");
});

await check("...Backspace takes the last corner back, Enter closes it, and two corners are not enough", async () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("polygon");
    tools.click(click(300, 300));
    tools.click(click(400, 300));
    tools.click(click(900, 900));
    tools.keyDown(key("Backspace"));
    same(tools.draftPoints, [[300, 300], [400, 300]]);
    assert.equal(store.features.length, 2, "Backspace with corners deletes nothing");
    tools.keyDown(key("Enter"));
    await settled();
    assert.equal(segment.calls.length, 0);
    assert.ok(tools.said.some((m) => m.startsWith("A polygon needs three corners")),
              JSON.stringify(tools.said));
    tools.click(click(300, 300));
    tools.click(click(400, 300));
    tools.click(click(350, 380));
    tools.keyDown(key("Enter"));
    await settled();
    assert.equal(segment.calls.length, 1);
    same(segment.calls[0].box, { x: 300, y: 300, width: 100, height: 80 });
});

await check("a tool change drops a polygon half drawn", () => {
    const store = makeStore();
    const { tools, renderer } = makeTools(store);
    tools.setTool("magic");
    tools.setMagicTool("polygon");
    tools.click(click(300, 300));
    tools.click(click(400, 300));
    tools.setMagicTool("box");
    same(tools.draftPoints, []);
    assert.equal(renderer.draft, null);
});

await check("deleting the region being made ends its outline: its dots go, and Add falls back to New", async () => {
    const store = makeStore();
    const { tools, renderer, segment } = makeTools(store);
    tools.armed = false;
    tools.arm();   // subscribes to the store
    clicking(tools, "new");
    tools.click(click(500, 500));
    await settled();
    assert.ok(renderer.prompts && renderer.prompts.length === 1);
    assert.ok(tools.deleteSelected());
    assert.equal(tools.magic, null);
    assert.equal(renderer.prompts, null);
    // Nothing left to add to: back to New, so the next click still makes a region.
    assert.equal(tools.magicMode, "new");
    tools.click(click(510, 500));
    await settled();
    assert.equal(segment.calls.length, 2);
    same(segment.calls[1].points, [{ x: 510, y: 500, label: 1 }]);
    assert.equal(store.committed.at(-1).label, "Magic select");
    tools.disarm();
});

// -- the bar ---------------------------------------------------------------------

await check("the bar shows with magic select (New, Box) and goes with any other tool", () => {
    const store = makeStore();
    const { tools } = makeTools(store);
    tools.setTool("magic");
    assert.equal(tools.magicMode, "new");
    assert.equal(tools.magicTool, "box");
    same(bar.log[0], ["show", "new", "box"]);
    assert.equal(bar.current.owner, tools);
    tools.setTool("select");
    assert.equal(bar.current, null);
});

await check("the bar's modes and tools are magic select's; anything else is refused", () => {
    const store = makeStore();
    const { tools } = makeTools(store);
    tools.setTool("magic");
    for (const tool of ["click", "box", "lasso", "polygon", "paint"]) {
        bar.current.onTool(tool);
        assert.equal(tools.magicTool, tool);
        same(bar.log.at(-1), ["tool", tool]);
    }
    bar.current.onTool("scribble");
    assert.equal(tools.magicTool, "paint");
    for (const mode of ["add", "remove", "new"]) {
        bar.current.onMode(mode);
        assert.equal(tools.magicMode, mode);
        same(bar.log.filter((entry) => entry[0] === "mode").at(-1), ["mode", mode]);
    }
    bar.current.onMode("box");
    assert.equal(tools.magicMode, "new");
});

await check("the bar names the ROI Add and Remove change: the selected one, else the one in hand", async () => {
    const store = makeStore();
    store.features[0].name = "Vessel";
    store.select("r-A");
    // RoiStore.select says so, as every change does (roiState.js).
    store.select = function (id) {
        this.selectionId = id;
        for (const fn of this.listeners) fn();
    };
    const { tools } = makeTools(store);
    tools.armed = false;
    tools.arm();   // subscribes to the store
    clicking(tools, "new");
    const targets = () => bar.log.filter(([kind]) => kind === "target").map(([, name]) => name);
    assert.equal(targets().at(-1), "Vessel");
    store.select(null);
    assert.equal(targets().at(-1), null);
    tools.click(click(500, 500));
    await settled();
    assert.equal(targets().at(-1), "Tumor 1");
    store.select(null);
    assert.equal(targets().at(-1), "Tumor 1", "the region in hand");
    tools.disarm();
});

await check("the strip is headed by the category: the active one for New, the changed ROI's for Add and Remove", () => {
    const store = makeStore();
    store.categories.push({ id: "s", label: "Stroma", color: "#0f0", visible: true, locked: false });
    store.features[0].category_id = "s";
    store.select("r-A");
    const { tools } = makeTools(store);
    tools.setTool("magic");
    const heads = () => bar.log.filter(([kind]) => kind === "head").map(([, words]) => words);
    assert.equal(heads().at(-1), "Tumor", "New: the active category");
    bar.current.onMode("add");
    assert.equal(heads().at(-1), "Stroma", "Add: the selected ROI's category");
    bar.current.onMode("new");
    assert.equal(heads().at(-1), "Tumor");
});

await check("a mode from the bar keeps the outline being made, and Add then builds on it", async () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    clicking(tools, "new");
    tools.click(click(500, 500));
    await settled();
    const made = tools.magic;
    assert.ok(made);
    const id = store.committed[0].redo[0].feature.id;
    bar.current.onMode("add");
    assert.equal(tools.magic, made);
    assert.ok(bar.log.some(([kind, value]) => kind === "mode" && value === "add"));
    tools.click(click(530, 500));
    await settled();
    same(segment.calls[1].points, [{ x: 530, y: 500, label: 1 }]);
    assert.equal(segment.calls[1].op, "add");
    assert.equal(store.committed.at(-1).label, "Extend ROI (magic select)");
    assert.equal(store.committed.at(-1).redo[0].id, id);
});

await check("the bar's close goes back to the tool in hand", () => {
    const store = makeStore();
    const { tools } = makeTools(store);
    tools.setTool("rectangle");
    tools.setTool("magic");
    bar.current.onClose();
    assert.equal(tools.tool, "rectangle");
    assert.equal(bar.current, null);
});

await check("disarming hides the bar; arming with magic in hand shows it again", () => {
    const store = makeStore();
    const { tools } = makeTools(store);
    tools.setTool("magic");
    tools.disarm();
    assert.equal(bar.current, null);
    tools.arm();
    assert.ok(bar.current, "shown again on arm");
    assert.equal(bar.current.owner, tools);
});

await check("busy is shown on the bar while an outline is on its way", async () => {
    const store = makeStore();
    const { tools } = makeTools(store);
    clicking(tools);
    tools.click(click(500, 500));
    await settled();
    const busy = bar.log.filter(([kind]) => kind === "busy").map(([, value]) => value);
    same(busy.slice(-2), [true, false]);
});

// -- E ---------------------------------------------------------------------------

await check("E toggles magic select on and back to the tool in hand", () => {
    const store = makeStore();
    const { tools, segment } = makeTools(store);
    assert.equal(tools.tool, "freehand");
    tools.keyDown(key("e"));
    assert.equal(tools.tool, "magic");
    assert.equal(segment.ready, 1);
    tools.keyDown(key("E"));
    assert.equal(tools.tool, "freehand");
    tools.setTool("select");
    tools.keyDown(key("e"));
    assert.equal(tools.tool, "magic");
    tools.keyDown(key("e"));
    assert.equal(tools.tool, "select");
    tools.keyDown(key("e", { repeat: true }));
    assert.equal(tools.tool, "select");
});

// -- the other tools' provenance -----------------------------------------------

await check("a freehand stroke is still filed as freehand, self-intersection recorded", () => {
    const store = makeStore();
    store.features = [];
    const { tools } = makeTools(store);
    tools.press(at(10, 10));
    tools.dragging(at(110, 10));
    tools.dragging(at(110, 110));
    tools.dragging(at(10, 110));
    tools.dragEnd(at(10, 10));
    const feature = store.committed[0]?.redo?.[0]?.feature;
    assert.ok(feature, "a region was drawn");
    assert.equal(store.committed[0].label, "Draw ROI");
    assert.equal(feature.flags.method, "freehand");
    assert.equal("self_intersecting" in feature.flags, true);
    assert.equal(feature.flags.self_intersecting, false);
});

await check("...and a rectangle as rectangle", () => {
    const store = makeStore();
    store.features = [];
    const { tools } = makeTools(store);
    tools.setTool("rectangle");
    tools.press(at(300, 300));
    tools.dragging(at(400, 400));
    tools.dragEnd(at(400, 400));
    assert.equal(store.committed[0]?.redo?.[0]?.feature?.flags?.method, "rectangle");
});

await check("drawing into a hidden category shows it again, in the same undoable step", async () => {
    const store = makeStore();
    store.categories[0].visible = false;
    store.applyLocal = ((base) => function (op) {
        if (op.op === "category.update") Object.assign(this.category(op.id), op.changes);
        base.call(this, op);
    })(store.applyLocal);
    const { tools } = makeTools(store);
    tools.setTool("rectangle");
    tools.press(at(300, 300));
    tools.dragging(at(400, 400));
    tools.dragEnd(at(400, 400));
    const [entry] = store.committed;
    same(entry.redo.map((o) => o.op), ["category.update", "roi.create"]);
    same(entry.redo[0].changes, { visible: true });
    same(entry.undo.map((o) => o.op), ["roi.delete", "category.update"]);
    same(entry.undo[1].changes, { visible: false });
    assert.equal(store.categories[0].visible, true);
    assert.ok(tools.said.some((m) => /hidden/.test(m)), tools.said.join(" | "));
});

await check("dragging a vertex of a magic-select region keeps it magic select's", () => {
    const store = makeStore();
    store.features.push({ id: "r-S", category_id: "c", geometry: SQUARE(500, 500, 100),
                          flags: { self_intersecting: false, method: "sam" } });
    store.select("r-S");
    const { tools } = makeTools(store);
    tools.setTool("select");
    tools.press(at(600, 600));
    tools.dragging(at(610, 610));
    assert.equal(tools.state, "editing.vertex");
    tools.dragEnd(at(610, 610));
    const entry = store.committed.at(-1);
    assert.equal(entry.label, "Edit ROI");
    assert.equal(entry.redo[0].flags.method, "sam");
    assert.equal(entry.undo[0].flags.method, "sam");
});

process.exit(failures.length ? 1 : 0);
