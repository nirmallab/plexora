/**
 * What the pages count of settings, help, locks, the notebook's own gestures
 * and the website's account link (tests/test_telemetry_features_notebook.py):
 * one gesture once, nothing for a refusal or a check, and the same work with
 * telemetry absent.
 *
 * Run directly:  node tests/js/telemetry_features_app_probe.mjs
 */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createContext, runInContext } from "node:vm";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const read = (rel) => readFileSync(join(REPO, "plexora", rel), "utf8");

async function check(label, fn) {
    await fn();
    console.log("ok  " + label);
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

/** From `start` to the line that is exactly `end`: one function of a shipped file. */
function piece(text, start, end) {
    const from = text.indexOf(start);
    assert.ok(from >= 0, `${start} is gone`);
    const to = text.indexOf(`\n${end}\n`, from);
    assert.ok(to > from, `no end of ${start}`);
    return text.slice(from, to + end.length + 1);
}

function page(extra = {}) {
    const said = [];
    const sent = [];
    const ctx = {
        console, setTimeout, clearTimeout, JSON, Promise, Object, Array, String, Set, Date, Error, Blob, encodeURIComponent,
        plexoraUrl: (path) => "/" + path,
        fetch: async (url, init = {}) => {
            sent.push([String(url), init.body ? JSON.parse(init.body) : null]);
            return { ok: true, status: 200, json: async () => ({}) };
        },
        PlexoraTelemetry: { enabled: true, use: (id, how) => said.push(how ? [id, how] : id),
                            friction: (id, kind) => said.push([id, kind]) },
        ...extra,
    };
    ctx.window = ctx;
    createContext(ctx);
    return { ctx, said, sent };
}

// -- settings --------------------------------------------------------------------

const SETTINGS = read("client/src/js/views/settingsPage.js");
const POST = piece(SETTINGS, "    const SETTING_WRITES", "    }") + "\n"
    + piece(SETTINGS, "    function postJson(", "    }") + "\n"
    + piece(SETTINGS, "    function readJson(", "    }")
    + "\nglobalThis.postJson = postJson;";

await check("a setting saved counts once; a check, a refusal and the licence do not", async () => {
    let answer = { ok: true, status: 200, json: async () => ({}) };
    const { ctx, said } = page({ fetch: async () => answer });
    runInContext(POST, ctx);
    await ctx.postJson("settings/pyramids", { compress: true });
    await ctx.postJson("/settings/nodes", {});
    assert.deepEqual(said, ["app.settings.change", "app.settings.change"]);
    for (const path of ["settings/data/check", "telemetry/send", "settings/license/activate", "settings/webdata/clear"]) {
        await ctx.postJson(path, {});
    }
    answer = { ok: false, status: 400, json: async () => ({ error: "no" }) };
    await ctx.postJson("settings/data", {});
    assert.equal(said.length, 2);
});

await check("settings save with telemetry absent", async () => {
    const { ctx } = page({ PlexoraTelemetry: undefined });
    runInContext(POST, ctx);
    assert.equal((await ctx.postJson("settings/advanced", {})).ok, true);
});

// -- help ------------------------------------------------------------------------

await check("a tool's help counts once when it opens, and nothing without help", async () => {
    const { ctx, said } = page({ PlexoraConfirm: { choose: async () => null },
                                 document: { createElement: () => ({ appendChild() {}, append() {}, addEventListener() {} }) } });
    runInContext(read("client/src/js/views/pluginHelp.js"), ctx);
    await ctx.PlexoraPluginHelp.open({ name: "x", label: "X", help: { summary: "What it does." } });
    assert.deepEqual(said, ["app.help.open"]);
    await ctx.PlexoraPluginHelp.open({ name: "x" });
    assert.equal(said.length, 1);
});

// -- the Pro modal ------------------------------------------------------------------

function pro(answer, extra = {}) {
    const made = page({ document: {}, location: {}, flaskVariables: {}, open() {}, ...extra });
    made.ctx.fetch = async (url, init = {}) => {
        if (init.method === "POST") made.sent.push(JSON.parse(init.body));
        return { json: async () => ({ license: { plan: "free", state: "free", trial_url: "https://x.test/start" } }) };
    };
    made.ctx.PlexoraConfirm = { choose: async () => answer, tell: async () => true };
    runInContext(read("client/src/js/services/proFeature.js"), made.ctx);
    return made;
}

await check("a lock is told when it opens, its way on when taken, and checkout when the trial page opens", async () => {
    const taken = pro("trial");
    await taken.ctx.PlexoraPro.explain({ entitlement: "ai:chat", label: "AI chat" });
    assert.deepEqual(taken.sent.map((b) => [b.event, b.feature]),
                     [["locked", "ai:chat"], ["lock_clicked", "ai:chat"], ["checkout", ""]]);
    const left = pro(null);
    await left.ctx.PlexoraPro.explain({ entitlement: "ai:chat" });
    assert.deepEqual(left.sent.map((b) => b.event), ["locked"]);
});

await check("with telemetry off or absent the modal answers the same and sends nothing", async () => {
    for (const PlexoraTelemetry of [undefined, { enabled: false }]) {
        const { ctx, sent } = pro("trial", { PlexoraTelemetry });
        assert.equal(await ctx.PlexoraPro.explain({ entitlement: "ai" }), "trial");
        assert.deepEqual(sent, []);
    }
});

// -- the notebook --------------------------------------------------------------------

await check("the notebook page says each word of a visit once, and goes by beacon", async () => {
    const beacons = [];
    const { ctx, sent } = page({ navigator: { sendBeacon: (url) => { beacons.push(url); return true; } },
                                 document: { visibilityState: "visible", addEventListener() {} }, addEventListener() {} });
    runInContext(read("plugins/scimap/static/scimapApi.js"), ctx);
    const tell = ctx.ScimapApi.usage;
    for (const event of ["phenotype_define", "phenotype_define", "phenotype_check", "left", "left"]) tell("nb1", event);
    tell("", "left");
    await settle();
    assert.deepEqual(sent.map(([, body]) => body.event), ["phenotype_define", "phenotype_check"]);
    assert.equal(beacons.length, 1);
});

await check("a step unfolded with a result is a result looked at; folding it, or one that never ran, is not", async () => {
    const { ctx, said } = page({ shownRun: (cell) => cell.run || null });
    runInContext(piece(read("plugins/scimap/static/scimapCells.js"), "    function fold(", "    }") + "\nglobalThis.fold = fold;", ctx);
    const ops = [];
    const view = { op: (op) => ops.push(op.collapsed) };
    ctx.fold({ id: "c1", collapsed: true, run: {} }, view);
    ctx.fold({ id: "c1", collapsed: false, run: {} }, view);
    ctx.fold({ id: "c2", collapsed: true }, view);
    assert.deepEqual(said, ["notebook.result.view"]);
    assert.deepEqual(ops, [false, true, false]);
});

// -- the website's account link ---------------------------------------------------------

const L = await import(pathToFileURL(join(REPO, "plexora/client/src/js/services/licenseClient.js")).href);

function website(python, platform) {
    const asked = [];
    const called = [];
    const client = L.createLicenseClient({
        store: L.memoryStore(), api: "https://api.biocognia.test/v1", version: "0.0.36", keys: {},
        fetch: async (url, init) => {
            const path = String(url).split("/v1")[1];
            const body = JSON.parse(init.body);
            called.push([path, Object.keys(body).sort(), init.headers]);
            const [status, answer] = platform(path, body);
            return new Response(JSON.stringify(answer), { status, headers: { "Content-Type": "application/json" } });
        },
        app: async (path, body) => { asked.push([path, body]); return python(path, body); },
    });
    return { client, asked, called };
}

await check("without a licence the page asks what is due and calls no platform", async () => {
    const { client, asked, called } = website(() => ({ success: true, kept: true, link: { install_id: "a".repeat(32) }, unlink: ["b"] }),
                                              () => [200, {}]);
    assert.equal(await client.linkAccount(), "none");
    assert.deepEqual(asked, [["/telemetry/account", {}]]);
    assert.deepEqual(called, []);
    const other = website(() => null, () => [200, {}]);
    assert.equal(await other.client.linkAccount(), "none");
});

await check("the notebook, the builder and the gate count a person's change where it is committed", () => {
    const gate = read("plugins/scimap/static/scimapGate.js");
    const builder = read("plugins/scimap/static/scimapBuilder.js");
    const { ctx, said } = page();
    ctx.S = { undo: [], redo: [], model: {}, sel: null, multi: null };
    ctx.C = {};
    runInContext("const snapshot = () => '{\"m\":{},\"sel\":null}'; const told = () => {}; const refresh = () => {}; const restore = () => {};\n"
        + /^function commit\(\).*$/m.exec(builder)[0] + "\n" + /^function undo\(\).*$/m.exec(builder)[0]
        + "\nglobalThis.go = { commit, undo };", ctx);
    ctx.go.undo();
    assert.deepEqual(said, [], "nothing to undo");
    ctx.go.commit();
    ctx.go.undo();
    assert.deepEqual(said, ["notebook.workflow.edit", ["notebook.workflow.edit", "undo"]]);
    assert.equal((gate.match(/counted\(\);/g) || []).length, 5, "drag, typed, same gate, clear, nudge");
});

await check("the notebook's reading help is one opening, however many places tell of it", async () => {
    const ws = read("plugins/scimap/static/scimapWorkspace.js");
    const { ctx } = page();
    const told = [];
    ctx.PlexoraTelemetry.useOnce = (id) => told.push(id);
    runInContext("globalThis.W = class {\n" + piece(ws, "        inspect(cellId, panelId, section) {", "        }") + "\n"
        + piece(ws, "        helpOpened() {", "        }") + "\n openInspector() {} };", ctx);
    const page_ = new ctx.W();
    page_.inspect(null, null, "data");
    assert.deepEqual(told, []);
    page_.inspect(null, null, "read");
    assert.deepEqual(told, ["notebook.help.open"]);
    ctx.PlexoraTelemetry = undefined;
    page_.inspect(null, null, "read");
});

await check("Segment & Quantify tells its license card once, the way taken and the purchase page", async () => {
    const pages = read("plugins/segquant/static/segquantPages.js");
    const told = [];
    const { ctx } = page({ PlexoraPro: { tell: (event, feature) => told.push([event, feature]) } });
    const made = [];
    ctx.h = (tag, attrs) => { made.push({ tag, attrs }); return {}; };
    ctx.button = (label, go) => { made.push({ label, go }); return {}; };
    ctx.caption = ctx.pill = ctx.card = ctx.action = () => ({});
    runInContext(piece(pages, "    function licenceGate(c) {", "    }") + "\nglobalThis.gate = licenceGate;", ctx);
    let opened = 0;
    const c = { state: { status: { licence: { purchase_url: "https://x.test" } } }, licenceDialog: () => { opened += 1; }, startTrial() {} };
    ctx.gate(c);
    ctx.gate(c);
    const seg = "segquant.mask.run";
    assert.deepEqual(told, [["locked", seg]]);
    made.find((m) => m.label === "Add license").go();
    assert.equal(opened, 1);
    made.find((m) => m.tag === "a").attrs.onclick();
    assert.deepEqual(told.slice(1), [["lock_clicked", seg], ["lock_clicked", seg], ["checkout", seg]]);
});
