/**
 * What the gating panel, Auto contrast and magic select count
 * (tests/test_telemetry_features_gating_qc.py): one gesture once, nothing for
 * a change no person made, and the same work with telemetry absent.
 *
 * The shipped methods, called on stand-ins.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const read = (rel) => readFileSync(join(REPO, "plexora", rel), "utf8");

const said = [];
const telemetry = {
    use: (id) => said.push(["use", id]),
    useOnce: (id) => { if (!said.some(([kind, was]) => kind === "once" && was === id)) said.push(["once", id]); },
    friction: (id, kind) => said.push([kind, id]),
};
const sandbox = {
    console, performance, setTimeout: () => 1, clearTimeout: () => {},
    document: { getElementById: () => null, querySelectorAll: () => [], addEventListener() {}, removeEventListener() {} },
    ChannelList: { events: { BRUSH_MOVE: "brush" } },
};
sandbox.window = sandbox;
createContext(sandbox);

/** One method's text, by brace matching that skips comments and strings. */
function method(text, name) {
    const signature = new RegExp(`\\n    (?:async )?${name}\\(`).exec(text);
    if (!signature) throw new Error(`method ${name} not found`);
    const start = signature.index + 1;
    let i = text.indexOf(") {\n", start) + 2;
    for (let depth = 0; i < text.length; i++) {
        const c = text[i];
        if (c === "/" && text[i + 1] === "/") { i = text.indexOf("\n", i); continue; }
        if (c === "/" && text[i + 1] === "*") { i = text.indexOf("*/", i) + 1; continue; }
        if (c === '"' || c === "'" || c === "`") {
            for (i++; text[i] !== c; i++) if (text[i] === "\\") i++;
            continue;
        }
        if (c === "{") depth++;
        else if (c === "}" && --depth === 0) return text.slice(start, i + 1);
    }
    throw new Error(`unterminated body for ${name}`);
}
const methods = (source, names) =>
    runInContext(`({\n${names.map((n) => method(source, n)).join(",\n")}\n})`, sandbox);

runInContext(read("plugins/gating/static/csvGatingList.js") + "\n"
    + read("plugins/gating/static/gatingSidebarController.js")
    + "\nglobalThis.Gating = GatingSidebarController; globalThis.List = CSVGatingList;", sandbox);
const { Gating, List } = sandbox;

const passed = [];
async function check(label, fn) {
    said.length = 0;
    sandbox.PlexoraTelemetry = telemetry;
    await fn();
    passed.push(label);
    console.log(`PASS ${label}`);
}

function panel() {
    const dataLayer = { getFullChannelName: (n) => n, gateDecimals: () => 1, gateValueDecimals: () => 1 };
    const asked = [];
    const self = {
        gateMarker: "A", autoBusy: false, preAutoGates: new Map(), dataLayer, asked,
        gatingList: {
            columns: ["A"], dataLayer, gating_channels: { A: [0, 100] }, selections: {}, hasGatingGMM: {},
            api: { getGatingGMM: async (channel, ids, options) => { asked.push(options); return { gate: 30 }; } },
            getGatingGMM: List.prototype.getGatingGMM,
        },
        sidebar: { databaseDescription: { A: { min: 0, max: 100 } }, isRestoring: () => false },
        eventHandler: { trigger() {} }, planes: null, gateSlider: null,
        updateGateThresholdLines() {}, sizeGateFields() {}, syncGateSlider() {}, paintQcNote() {}, persistGatingList() {},
    };
    for (const name of ["onAutoClick", "autoGate", "setGateRange", "normalizeGateRange", "getGateRange",
                        "scheduleSaveGating", "updateGateReadout", "syncAutoButton", "revertGate"]) {
        self[name] = Gating.prototype[name];
    }
    return self;
}
const { SELECTION_CHANGED: DONE } = List.events;
const MOVING = Object.values(List.events).find((name) => name !== DONE);

await check("a drag is one adjustment and one commit", async () => {
    const self = panel();
    for (let at = 10; at < 40; at++) self.setGateRange([at, 100], MOVING);
    self.setGateRange([40, 100], DONE);
    assert.deepEqual(said, [["once", "gating.gate.adjust"], ["use", "gating.gate.commit"]]);
});

await check("an agent's look at a gate counts nothing", async () => {
    const self = panel();
    self.setGateRange([10, 100], MOVING, { quiet: true });
    self.setGateRange([10, 100], DONE, { quiet: true });
    assert.deepEqual(said, []);
});

await check("Auto is told to the server, not counted as a hand's commit, and its way back is an undo", async () => {
    const self = panel();
    await self.onAutoClick();
    assert.deepEqual(self.asked.map((o) => o.auto), [true]);
    assert.deepEqual([...self.gatingList.gating_channels.A], [30, 100]);
    assert.deepEqual(said, []);
    self.revertGate("A");
    assert.deepEqual(said, [["undo", "gating.auto.run"]]);
    assert.deepEqual([...self.gatingList.gating_channels.A], [0, 100]);
});

await check("a gate is set the same without telemetry", async () => {
    delete sandbox.PlexoraTelemetry;
    const self = panel();
    self.setGateRange([40, 100], DONE);
    assert.deepEqual([...self.gatingList.gating_channels.A], [40, 100]);
});

const SIDEBAR = methods(read("client/src/js/views/viewerSidebar.js"), ["onSlotAutoClick", "revertSlotRange"]);
function contrast(fit) {
    const slot = { index: 0, name: "DNA", range: [0, 900], curve: null, enabled: true };
    let saves = 0;
    return Object.assign(Object.create(SIDEBAR), {
        channelSlots: [slot], slot, markerRangeOverrides: new Map(),
        toRawRangeForSlot: (s) => s.range, syncSlotAutoButton() {},
        scheduleSaveChannels() { saves += 1; }, saves: () => saves,
        setSlotRange(index, range) { slot.range = [...range]; },
        async autoChannel() { assert.equal(slot.autoPress, "running"); return fit(slot); },
    });
}

await check("Auto contrast is told with the next save, landed or not", async () => {
    const bar = contrast((slot) => { slot.range = [100, 500]; return true; });
    await bar.onSlotAutoClick(0);
    assert.equal(bar.slot.autoPress.ok, true);
    assert.deepEqual([...bar.slot.autoPress.before], [0, 900]);
    assert.equal(bar.saves(), 1);
    const failed = contrast(() => false);
    await failed.onSlotAutoClick(0);
    assert.equal(failed.slot.autoPress.ok, false);
    assert.deepEqual(said, []);
});

await check("its Revert is an undo, and Clear's is not", async () => {
    const bar = contrast((slot) => { slot.range = [100, 500]; return true; });
    await bar.onSlotAutoClick(0);
    await bar.onSlotAutoClick(0);
    assert.deepEqual(said, [["undo", "view.contrast.auto"]]);
    assert.equal(bar.slot.autoPress, "undone");
    assert.deepEqual([...bar.slot.range], [0, 900]);
    bar.slot.autoPress = null;
    bar.slot.preAutoRange = { range: [5, 6], override: null };
    bar.revertSlotRange(0);
    assert.equal(bar.slot.autoPress, null);
    assert.equal(said.length, 1);
});

const TOOLS = methods(read("plugins/roi/static/roiTools.js"), ["commitGeometry"]);
await check("an outline magic select drew says so, and a hand on it does not", async () => {
    sandbox.RoiGeometry = { isVertexEditable: () => false };
    const ops = [];
    const tools = Object.assign(Object.create(TOOLS), {
        store: { image: "default", commit: (entry) => ops.push(entry) },
        renderer: { invalidate() {}, schedule() {} },
    });
    const feature = { id: "r", flags: { method: "sam" } };
    tools.commitGeometry(feature, { a: 1 }, { a: 2 }, { method: "sam" });
    tools.commitGeometry(feature, { a: 1 }, { a: 3 });
    assert.deepEqual(ops.map((e) => [e.redo[0].by, e.undo[0].by, e.redo[0].flags.method]),
                     [["magic", undefined, "sam"], [undefined, undefined, "sam"]]);
});

console.log(`all checks passed (${passed.length})`);
