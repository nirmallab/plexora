/**
 * The notebook start page's arrangement (scimapArrange.js), with no browser:
 * which folders it takes, when it goes straight to the review, and what a
 * changed mask sends.
 *
 * Run directly:  node tests/js/scimap_arrange_probe.mjs
 */
import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const SOURCE = join(dirname(fileURLToPath(import.meta.url)), "../../plexora/plugins/scimap/static/scimapArrange.js");

function h(tag, attrs, ...kids) {
    const node = { tag, attrs: attrs || {}, kids: kids.flat().filter((k) => k !== null && k !== undefined && k !== false),
        dataset: {}, style: {}, hidden: false, value: (attrs || {}).value || "", classList: { add() {}, remove() {} },
        replaceChildren(...k) { node.kids = k; }, append(...k) { node.kids.push(...k); }, prepend(k) { node.kids.unshift(k); },
        querySelector: (sel) => find(node, (n) => n.tag && (n.tag.includes(sel) || sel === "textarea" && n.tag === "textarea")) || h("stub"),
        focus() {}, select() {} };
    return node;
}
function find(node, test) {
    for (const kid of node.kids || []) {
        if (typeof kid !== "object") continue;
        if (test(kid)) return kid;
        const inner = find(kid, test);
        if (inner) return inner;
    }
    return null;
}
const text = (node) => (typeof node === "object" ? (node.kids || []).map(text).join(" ") : String(node));

const none = { assign: [], exclude: [], detach: [], new_project: [], rename: {}, learn: [] };
const table = { path: "/d/cells.csv", name: "cells.csv", rel: "cells.csv" };
const project = (k, mask) => ({ id: `p${k}`, name: `core${k}`, kind: "image", image: { path: `/d/core${k}.tif`, name: `core${k}.tif`, rel: `core${k}.tif` },
    mask: mask ? { path: `/d/${mask}.tif`, name: `${mask}.tif`, rel: `${mask}.tif` } : null, table });
const plan = (o = {}) => ({ pending: false, progress: { stage: "done" }, counts: { projects: 2, images: 2, tables: 1, masks: 2, bundles: 0, files: 5 },
    projects: [project(1, "a"), project(2, "b")], unassigned: [], excluded: [], overrides: none,
    arrange: { status: "ready", read: true, needs: [], notes: [], sheets: [], sheet: null, tables: [], samples: { columns: [], rows: {} },
        projects: { p1: { cells: 10 }, p2: { cells: 12 } }, name: null, reply: null, problem: null }, ...o });

function page(scan, money = { available: true, can_send: true, credits: 10, share: 1 }) {
    const asked = [], picks = [];
    const context = createContext({ window: {}, console, JSON, Promise, Set, Map, Error, Object, setTimeout, document: { activeElement: null },
        plexoraUrl: (p) => p,
        fetch: async (path, init) => {
            const body = init.body ? JSON.parse(init.body) : undefined;
            asked.push({ path, method: init.method, body });
            return { ok: true, status: 200, json: async () => (path === "/datasets/arrange" ? money : { token: "t", ...scan }) };
        } });
    context.window = Object.assign(context, {
        ScimapDom: { h, n: (v) => String(v), icon: (name) => h("i", { name }), button: (label, attrs) => h("button", attrs, label) },
        ScimapIcons: { intelligence: () => h("mark") },
        ScimapUi: { pickList: (_anchor, o) => picks.push(o), float() {} } });
    runInContext(readFileSync(SOURCE, "utf8"), context, { filename: SOURCE });
    const seen = [];
    const arrange = new context.ScimapArrange.Arrange({ ws: { toast: (m) => seen.push(`toast ${m}`) }, onReady: () => seen.push("review"),
        onBack: () => seen.push("back"), onOpen: () => seen.push("open") });
    return { arrange, asked, picks, seen };
}

let count = 0;
async function check(name, fn) { await fn(); count += 1; console.log(`ok  ${name}`); }

await check("a folder with no images, or images alone, is left to the page's own list", async () => {
    for (const counts of [{ projects: 0, images: 0, tables: 3, bundles: 0 }, { projects: 3, images: 3, tables: 0, bundles: 0 }]) {
        const { arrange, asked } = page(plan({ counts }));
        assert.equal(await arrange.read("/d"), false);
        assert.ok(asked.some((a) => a.path.endsWith("/cancel")), "its scan is stopped");
    }
});

await check("what the rules answer goes straight to the review, and asks nothing", async () => {
    const { arrange, asked, seen } = page(plan());
    assert.equal(await arrange.read("/d/study"), true);
    assert.deepEqual(seen, ["review"]);
    assert.deepEqual(asked.filter((a) => a.path.endsWith("/t/arrange")).map((a) => a.body), [{ ask: false }]);
    assert.ok(text(arrange.review).includes("2 images · 2 masks · 22 cells"));
});

await check("what is left open waits for Arrange, unless nothing can be asked", async () => {
    const open = plan({ projects: [project(1), project(2)], unassigned: [{ kind: "mask", path: "/d/a.tif", name: "a.tif", rel: "a.tif" }] });
    open.arrange = { ...open.arrange, needs: ["masks"] };
    const asking = page(open);
    await asking.arrange.read("/d");
    assert.deepEqual(asking.seen, []);
    assert.ok(text(asking.arrange.found).includes("Not matched yet"));
    const broke = page(open, { available: true, can_send: false, message: "No AI credits remaining.", action: { label: "Get credits", url: "x" } });
    await broke.arrange.read("/d");
    assert.deepEqual(broke.seen, ["review"]);
    assert.ok(text(broke.arrange.review).includes("Get credits"));
    const without = page(open, { available: false });
    await without.arrange.read("/d");
    assert.ok(!text(without.arrange.review).includes("credits"));
});

await check("a mask is moved from the image that has it, and a table of every image's cells stays", async () => {
    const { arrange, asked, picks } = page(plan());
    await arrange.read("/d");
    arrange.slot(arrange.scan.projects[0], "mask").attrs.onclick();
    const pick = picks.pop();
    assert.deepEqual(Array.from(pick.items, (i) => i.label), ["a.tif", "No mask", "b.tif"]);
    await pick.onChange("/d/b.tif");
    assert.deepEqual(asked.pop().body.overrides.assign, [{ path: "/d/b.tif", project: "p1", slot: "mask" }]);
    await pick.onChange("");
    assert.deepEqual(asked.pop().body.overrides.detach, ["/d/a.tif"]);
    assert.equal(arrange.slot(arrange.scan.projects[0], "table").attrs?.onclick, undefined);
});

console.log(`\n${count} checks passed`);
