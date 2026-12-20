/**
 * What the ROI panel carries from one image of a dataset to the next.
 *
 * Owner, 2026-12-20: the categories used anywhere in the dataset this session,
 * and the most recently made one, follow the user from image to image, with
 * the select tool in hand on arrival. None is saved until an ROI is drawn in
 * it; the rest (the default, an old empty one, one made earlier and never used)
 * stay behind. Drives the real roiState.js and roiSidebarController.js in
 * node:vm.
 *
 * Run directly:  node tests/js/roi_carry_probe.mjs
 * Prints one "ok  <check>" or "FAIL  <check>" line per check; exit 1 on a failure.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const STATIC = join(REPO, "plexora/plugins/roi/static");

const win = { PlexoraToolLoader: { activeTool: () => "roi" } };
win.window = win;
const ctx = createContext({ window: win, console, setTimeout, clearTimeout, crypto: globalThis.crypto, document: {} });
runInContext(readFileSync(join(STATIC, "roiState.js"), "utf8") + ";globalThis.__Store = RoiStore;", ctx);
runInContext(readFileSync(join(STATIC, "roiSidebarController.js"), "utf8") + ";globalThis.__Panel = RoiSidebarController;", ctx);

const sent = [];
function api(categories = []) {
    return {
        getState: async () => ({ ok: true, data: { success: true, schema_version: 1, revision: 0, image: "default",
            categories: categories.map((c) => ({ visible: true, locked: false, sort_order: 0, ...c })), features: [] } }),
        postOperations: async (base, ops) => { sent.push(...ops); return { ok: true, data: { success: true, revision: base + 1 } }; },
    };
}

/** A panel on a freshly opened image: the store loaded, the tools a stand-in. */
async function panel(categories) {
    const store = new ctx.__Store({ datasource: "probe" }, api(categories));
    await store.load();
    const tools = { armed: false, tool: null, arm() { this.armed = true; }, setTool(t) { this.tool = t; } };
    const p = Object.create(ctx.__Panel.prototype);
    Object.assign(p, { store, tools, syncToolbar() {}, render() {}, notify() {}, _carryTaken: false, _carriedUsed: new Set(), _recentId: null });
    return p;
}

const draw = (p, categoryId, id = "r-" + Math.random()) => p.store.commit({
    label: "Draw ROI",
    redo: [{ op: "roi.create", image: "default", feature: { id, category_id: categoryId, geometry: {} } }],
    undo: [{ op: "roi.delete", image: "default", id }],
});
const labels = (state) => state ? JSON.parse(JSON.stringify(state.categories.map((c) => c.label))) : null;

let failed = 0;
async function check(name, fn) {
    try { await fn(); console.log(`ok  ${name}`); }
    catch (error) { failed += 1; console.log(`FAIL  ${name}\n      ${String(error.message).split("\n").join("\n      ")}`); }
}

await check("arriving, the carried categories are there unsaved, the carried one active, select in hand", async () => {
    const p = await panel([{ id: "c-1", label: "tumor", color: "#111" }]);
    await p.applyCarryState({ categories: [{ label: "Tumor", color: "#f00" }, { label: "Stroma", color: "#0f0" }], active: "Stroma" });
    assert.deepEqual(p.store.categories.map((c) => c.label + (p.store.isProvisional(c.id) ? "*" : "")), ["tumor", "Stroma*"]);
    assert.equal(p.store.activeCategory.label, "Stroma");
    assert.equal(p.tools.tool, "select");
    assert.equal(p.store.queue.length, 0);
});

await check("an image with none takes the carried ones instead of the default", async () => {
    const p = await panel([]);
    p.ensureDefaultCategory = ctx.__Panel.prototype.ensureDefaultCategory;
    win.PlexoraCarryOver = { current: () => ({ components: { tools: { loaded: [{ name: "roi", state: { categories: [{ label: "Tumor" }] } }] } } }) };
    p.ensureDefaultCategory();
    assert.equal(p.store.categories.length, 0, "no default while the carry is on its way");
    await p.applyCarryState({ categories: [{ label: "Tumor" }], active: "Tumor" });
    assert.deepEqual(p.store.categories.map((c) => c.label), ["Tumor"]);
    delete win.PlexoraCarryOver;
});

await check("walked past with nothing drawn, the used ones and the latest made go on; the rest stay", async () => {
    const p = await panel([]);
    await p.applyCarryState({ categories: [{ label: "artifacts", used: true }, { label: "new roi" },
                                           { label: "example", recent: true }], active: "example" });
    const carried = p.captureCarryState();
    assert.deepEqual(labels(carried), ["artifacts", "example"]);
    assert.equal(sent.filter((op) => op.op === "category.create").length, 0, "nothing saved");
});

await check("through three images: a used one and the latest made follow, saved only where drawn", async () => {
    // Image 1: Tumor drawn in; Stroma made and left; Immune made last.
    const one = await panel([]);
    one.createCategory("Tumor");
    draw(one, one.store.categories.find((c) => c.label === "Tumor").id);
    one.createCategory("Stroma");
    one.createCategory("Immune");
    const fromOne = one.captureCarryState();
    assert.deepEqual(labels(fromOne), ["Tumor", "Immune"]);
    // Image 2: walked past, nothing drawn.
    const two = await panel([]);
    await two.applyCarryState(fromOne);
    const fromTwo = two.captureCarryState();
    assert.deepEqual(labels(fromTwo), ["Tumor", "Immune"]);
    assert.deepEqual(JSON.parse(JSON.stringify(two.store.categories.map((c) => two.store.isProvisional(c.id)))), [true, true]);
    // Image 3: Immune drawn in, so it is saved there; both still follow.
    const three = await panel([]);
    await three.applyCarryState(fromTwo);
    sent.length = 0;
    draw(three, three.store.categories.find((c) => c.label === "Immune").id);
    await three.store.flush();
    assert.deepEqual(sent.map((op) => op.op + ":" + (op.category?.label || "")), ["category.create:Immune", "roi.create:"]);
    assert.deepEqual(labels(three.captureCarryState()), ["Tumor", "Immune"]);
});

await check("a newer category made replaces the latest made; the older, unused, stays behind", async () => {
    const p = await panel([]);
    await p.applyCarryState({ categories: [{ label: "Immune", recent: true }], active: "Immune" });
    p.createCategory("Vessel");
    assert.deepEqual(labels(p.captureCarryState()), ["Vessel"]);
});

await check("the default alone, unused, is not carried", async () => {
    const p = await panel([]);
    p.ensureDefaultCategory();
    assert.equal(p.store.categories.length, 1);
    assert.equal(p.captureCarryState(), null);
});

await check("an old empty category, saved before, is not carried either", async () => {
    const p = await panel([{ id: "c-old", label: "leftover", color: "#999" }]);
    p.store.tidy();
    assert.equal(p.captureCarryState(), null);
});

console.log(failed ? `\n${failed} check(s) failed` : "\nall checks held");
process.exit(failed ? 1 : 0);
