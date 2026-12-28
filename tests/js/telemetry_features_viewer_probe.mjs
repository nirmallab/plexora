/**
 * The viewer's page-side counting: one count per committed gesture, none for
 * a change the page makes itself, and nothing breaks without telemetry.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const read = (path) => readFileSync(join(REPO, "plexora", path), "utf8");

let checks = 0;
async function check(label, fn) {
    await fn();
    checks += 1;
    console.log("  ok  " + label);
}

function page({ telemetry = true } = {}) {
    const seen = [];
    const ctx = { console, seen, setTimeout: () => 0, clearTimeout: () => {},
                  CustomEvent: class { constructor(type, init) { this.type = type; Object.assign(this, init); } },
                  dispatchEvent: () => true, addEventListener: () => {},
                  localStorage: { getItem: () => null, setItem: () => {} } };
    ctx.window = ctx;
    if (telemetry) {
        ctx.PlexoraTelemetry = {
            use: (id, how) => seen.push(["use", id, how]),
            useOnce: (id, how) => seen.push(["once", id, how]),
            flow: (name, from, to) => seen.push(["flow", from, to]),
            friction: (id, kind) => seen.push(["friction", id, kind]),
        };
    }
    createContext(ctx);
    return ctx;
}

function load(ctx, path, name) {
    runInContext(read(path) + (name ? `\n;globalThis.${name} = ${name};` : ""), ctx);
    return name ? ctx[name] : ctx;
}

const plain = (value) => JSON.parse(JSON.stringify(value));

await check("a region edit is named from its operations", () => {
    const RoiStore = load(page(), "plugins/roi/static/roiState.js", "RoiStore");
    const of = (...ops) => plain(RoiStore.featureOf(ops) ?? null);
    assert.deepEqual(of({ op: "roi.create", feature: { flags: { method: "freehand" } } }),
                     { feature: "roi.region.create", how: "brush" });
    assert.deepEqual(of({ op: "roi.create", feature: { flags: { method: "sam" } } }),
                     { feature: "roi.region.create", how: "magic" });
    assert.deepEqual(of({ op: "roi.delete" }), { feature: "roi.region.delete" });
    assert.deepEqual(of({ op: "roi.update_geometry" }), { feature: "roi.region.edit" });
    assert.equal(of({ op: "roi.update_properties", changes: { visible: false } }), null);
    assert.equal(of({ op: "category.create" }), null);
});

for (const telemetry of [true, false]) {
    await check(`regions commit, undo and redo with telemetry ${telemetry ? "on" : "off"}`, () => {
        const ctx = page({ telemetry });
        const RoiStore = load(ctx, "plugins/roi/static/roiState.js", "RoiStore");
        const store = Object.create(RoiStore.prototype);
        Object.defineProperty(store, "editable", { value: true });
        Object.assign(store, { undoStack: [], redoStack: [], applyLocal: () => {},
                               enqueue: () => {}, changed: () => {}, announceEdit: () => {} });
        const entry = { redo: [{ op: "roi.create", feature: { flags: { method: "polygon" } } }],
                        undo: [{ op: "roi.delete" }] };
        assert.equal(store.commit(entry), true);
        store.undo();
        store.redo();
        assert.deepEqual(ctx.seen, telemetry ? [
            ["use", "roi.region.create", "polygon"],
            ["friction", "roi.region.create", "undo"],
            ["friction", "roi.region.create", "redo"]] : []);
    });
}

await check("a figure edit counts once per step, a merged one not again", async () => {
    const ctx = page();
    const State = load(ctx, "plugins/figure_builder/static/figureDocumentState.js",
                       "FigureDocumentState");
    const state = new State({ api: {}, figureId: "f" });
    state.document = { pages: [] };
    Object.assign(state, { _snapshot: () => ({}), _persist: () => Promise.resolve(true),
                           _send: () => Promise.resolve(true), _restore: () => {},
                           _apply: () => Promise.resolve(true), _emit: () => {},
                           _queue: () => Promise.resolve(true), _notify: () => {} });
    try { await state.commit([{ op: "x" }], () => {}); } catch { /* no server here */ }
    assert.equal(ctx.seen.filter((row) => row[1] === "figure.panel.edit").length, 1);
});

await check("choosing cells counts once; clearing does not", () => {
    const ctx = page();
    load(ctx, "client/src/js/services/cellSelection.js");
    const cells = ctx.PlexoraCellSelection;
    cells.set({ a: [1, 2] }, { source: "lasso" });
    cells.set({ a: [] }, { source: "lasso" });
    cells.clear();
    assert.deepEqual(plain(ctx.seen.map((row) => row.slice(0, 2))),
                     [["once", "explorer.cells.select"]]);
});

await check("channel and contrast gestures are debounced counts", () => {
    const ctx = page();
    const Sidebar = load(ctx, "client/src/js/views/viewerSidebar.js", "ViewerSidebar");
    Sidebar.prototype.countChannelToggle.call({});
    Sidebar.prototype.countContrast.call({});
    assert.deepEqual(plain(ctx.seen), [["once", "view.channel.toggle", null],
                                       ["once", "view.contrast.set", "manual"]]);
});

await check("the import flow moves once per step and ends once", () => {
    const ctx = page();
    const source = read("client/src/js/views/importSample.js");
    const flowTo = source.match(/ {4}function flowTo\(step\) \{[\s\S]*?\n {4}\}/)[0];
    runInContext(`var state = { flowStep: "pick" };\n${flowTo}\n`
        + `for (const s of ["inspect", "inspect", "preview", "configure", "register", `
        + `"completed", "abandoned"]) flowTo(s);`, ctx);
    assert.deepEqual(plain(ctx.seen).map((row) => row[2]),
                     ["inspect", "preview", "configure", "register", "completed"]);
});

console.log(`${checks} checks passed`);
