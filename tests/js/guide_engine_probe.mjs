/**
 * The guided-analysis state machine: services/guideEngine.js, with numbers.
 *
 * Every rule the card depends on, driven by server states and clicks with a
 * clock passed in: baseline against the user's own action, latching and the
 * three ways a latch is released, a rerun that must not flicker, gentle
 * auto-advance, Next/Skip, event steps, choices, detours, and where a
 * resumed guide stands.
 *
 * Run directly: `node tests/js/guide_engine_probe.mjs`
 * Prints `ok  <check>` per check held; exit 1 if any did not.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SOURCE = join(REPO, "plexora", "client", "src", "js", "services", "guideEngine.js");
const context = createContext({ window: {} });
runInContext(readFileSync(SOURCE, "utf8"), context, { filename: "guideEngine.js" });
const Engine = context.window.PlexoraGuideEngine;

/** Deep equality across the vm boundary (the engine's objects have the
 *  context's prototypes). */
const plain = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));
const same = (actual, expected, message) => assert.deepEqual(plain(actual), plain(expected), message);

const failures = [];
function check(name, fn) {
    try {
        fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failures.push(name);
        console.log(`FAIL  ${name}\n      ${String(error && error.stack || error).split("\n").join("\n      ")}`);
    }
}

// -- a guide ------------------------------------------------------------------

const TEXT = { why: "", how: "", look: "", next: "", more: "", done: "", outdated: "" };
const step = (id, extra = {}) => ({
    id, title: id, host: "scimap.notebook", target: null, text: { ...TEXT },
    complete: { has_when: true, on: null, skip_when: false }, advance: "auto", prefer: null, docs: [],
    ...extra,
});
const read = (id, on = null, extra = {}) => step(id, {
    complete: { has_when: false, on, skip_when: false }, advance: "manual", ...extra,
});

const GUIDE = {
    id: "first", title: "First analysis", summary: "", version: 1, docs: [],
    stages: [
        { id: "prep", title: "Prepare", optional: false, requires: [], choose: null,
          steps: [step("prep/data/open"), read("prep/data/read")] },
        { id: "quality", title: "Quality", optional: false, requires: [], choose: null,
          steps: [step("quality/qc/add"), step("quality/qc/run"), step("quality/qc/check", { advance: "manual" }),
                  read("quality/qc/look", "click")] },
        { id: "identity", title: "Cell types", optional: false, requires: [], steps: [],
          choose: { prompt: "How will cells get types?", options: [
              { id: "gating", title: "Gating", summary: "",
                steps: [step("identity/gating/gate"), read("identity/gating/saved", "signal:gating.saved")] },
              { id: "cluster", title: "Clustering", summary: "",
                steps: [step("identity/cluster/add"), step("identity/cluster/run")] },
          ] } },
        { id: "spatial", title: "Spatial", optional: false, requires: ["identity"], choose: null,
          steps: [step("spatial/distance/add", { text: { ...TEXT, why: "Distances from {@quality/qc/add.label} ." } }),
                  step("spatial/distance/run")] },
    ],
};
const ALL = [];
for (const stage of GUIDE.stages) {
    for (const s of stage.steps) ALL.push(s.id);
    for (const o of (stage.choose && stage.choose.options) || []) for (const s of o.steps) ALL.push(s.id);
}

/** A server state: which predicates hold, on which cells. */
function state({ met = [], skip = [], basis = {}, cells = {}, stages = {}, live = {}, bindings = {} } = {}) {
    const steps = {};
    for (const id of ALL) {
        steps[id] = { met: met.includes(id), skip: skip.includes(id), failed: false, basis: basis[id] || null };
    }
    return { rev: 1, guide: "first", facts: { mode: "imaging" }, steps, stages, cells, bindings, live };
}

const types = (fx) => fx.map((e) => e.type);
const opsOf = (fx) => fx.filter((e) => e.type === "save").flatMap((e) => e.ops);
const find = (fx, type) => fx.find((e) => e.type === type);

/** An engine standing on `at`, everything before it walked past. */
function standingOn(at, { opts = {}, base = {} } = {}) {
    const engine = Engine.create(GUIDE, { guides: { first: { current: at } } }, opts);
    engine.apply(state(base), 0);
    assert.equal(engine.currentId(), at);
    return engine;
}

// -- checks -------------------------------------------------------------------

check("baseline: what the notebook already had is latched by baseline, and the guide starts at the first step not done", () => {
    const engine = Engine.create(GUIDE, null, {});
    const fx = engine.apply(state({ met: ["prep/data/open", "quality/qc/add"],
                                    basis: { "quality/qc/add": { cell_id: "c1", run_id: "r1" } },
                                    cells: { c1: { state: "done", tool: "qc" } } }), 0);
    assert.equal(engine.markOf("prep/data/open").by, "baseline");
    assert.equal(engine.markOf("quality/qc/add").by, "baseline");
    same(engine.markOf("quality/qc/add").basis, { cell_id: "c1", run_id: "r1" });
    assert.equal(engine.currentId(), "prep/data/read");
    assert.ok(!fx.some((e) => e.type === "complete"), "baseline is not news");
    const ops = opsOf(fx);
    assert.ok(ops.some((o) => o.op === "mark" && o.step === "prep/data/open" && o.by === "baseline"));
    assert.ok(ops.some((o) => o.op === "set_current" && o.step === "prep/data/read"));
    assert.equal(engine.isBaseline("quality/qc/add"), true);
});

check("done now on the current step is latched by action and moves on 900 ms later, through tick", () => {
    const engine = standingOn("quality/qc/add");
    const fx = engine.apply(state({ met: ["quality/qc/add"], basis: { "quality/qc/add": { cell_id: "c1", run_id: "r1" } },
                                    cells: { c1: { state: "done", tool: "qc" } } }), 1000);
    same(find(fx, "complete"), { type: "complete", step: "quality/qc/add", by: "action" });
    assert.equal(engine.currentId(), "quality/qc/add", "no jump on the tick mark itself");
    assert.equal(engine.pendingAt(), 1000 + Engine.ADVANCE_MS);
    same(engine.tick(1500), []);
    const moved = engine.tick(1900);
    same(find(moved, "advance"), { type: "advance", from: "quality/qc/add", to: "quality/qc/run", why: "auto" });
    assert.ok(opsOf(moved).some((o) => o.op === "set_current" && o.step === "quality/qc/run"));
});

check("done elsewhere is latched by state, quietly: no advance, the user stays where they are", () => {
    const engine = standingOn("quality/qc/run");
    const fx = engine.apply(state({ met: ["spatial/distance/add"] }), 10);
    same(find(fx, "complete"), { type: "complete", step: "spatial/distance/add", by: "state" });
    assert.equal(engine.markOf("spatial/distance/add").by, "state");
    assert.equal(engine.pendingAt(), null);
    assert.equal(find(fx, "advance"), undefined);
    assert.equal(engine.currentId(), "quality/qc/run");
});

check("auto-advance waits while defer() says the user is busy; a manual step never moves on by itself", () => {
    let busy = true;
    const engine = standingOn("quality/qc/run", { opts: { defer: () => busy } });
    engine.apply(state({ met: ["quality/qc/run"] }), 0);
    same(engine.tick(1000), [], "pointer in the card: wait");
    assert.equal(engine.currentId(), "quality/qc/run");
    assert.ok(engine.pendingAt() !== null, "still waiting, not forgotten");
    busy = false;
    assert.equal(find(engine.tick(1300), "advance").to, "quality/qc/check");
    const fx = engine.apply(state({ met: ["quality/qc/run", "quality/qc/check"] }), 2000);
    assert.equal(find(fx, "complete").by, "action");
    assert.equal(engine.pendingAt(), null, "advance: manual");
    same(engine.tick(99999), []);
    assert.equal(engine.currentId(), "quality/qc/check");
});

check("a rerun (done, queued, running, done) never flickers the mark, and one false state does not release it", () => {
    const engine = standingOn("quality/qc/add");
    const basis = { "quality/qc/add": { cell_id: "c1", run_id: "r1" } };
    engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: "done" } } }), 0);
    const seen = [];
    for (const cellState of ["queued", "running", "done"]) {
        seen.push(...engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: cellState } } }), 1));
    }
    assert.ok(!seen.some((e) => e.type === "release" || e.type === "complete"), JSON.stringify(seen));
    const once = engine.apply(state({ met: [], cells: { c1: { state: "running" } } }), 2);
    assert.ok(!once.some((e) => e.type === "release"));
    assert.equal(engine.statusOf("quality/qc/add"), "done");
    assert.equal(engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: "done" } } }), 3)
        .filter((e) => e.type !== "save").length, 0);
});

check("a latched step is released when the cell it was done on is gone", () => {
    const engine = standingOn("quality/qc/add");
    const basis = { "quality/qc/add": { cell_id: "c1", run_id: "r1" } };
    engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: "done" } } }), 0);
    const fx = engine.apply(state({ met: ["quality/qc/add"], basis, cells: {} }), 1);
    same(find(fx, "release"), { type: "release", step: "quality/qc/add", why: "gone" });
    assert.ok(opsOf(fx).some((o) => o.op === "unmark" && o.step === "quality/qc/add"));
    assert.equal(engine.statusOf("quality/qc/add"), "todo");
});

check("a latched step is released when the cell it was done on is out of date, and latches again once rerun", () => {
    const engine = standingOn("quality/qc/add");
    const basis = { "quality/qc/add": { cell_id: "c1", run_id: "r1" } };
    engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: "done" } } }), 0);
    engine.tick(5000);   // moved on to run
    const fx = engine.apply(state({ met: ["quality/qc/add"], basis, cells: { c1: { state: "outdated" } } }), 6000);
    same(find(fx, "release"), { type: "release", step: "quality/qc/add", why: "outdated" });
    const again = engine.apply(state({ met: ["quality/qc/add"], basis: { "quality/qc/add": { cell_id: "c1", run_id: "r2" } },
                                       cells: { c1: { state: "done" } } }), 7000);
    same(find(again, "complete"), { type: "complete", step: "quality/qc/add", by: "state" });
    assert.equal(engine.markOf("quality/qc/add").basis.run_id, "r2");
});

check("a latched step is released after three server states in a row with its predicate false", () => {
    const engine = standingOn("quality/qc/run");
    engine.apply(state({ met: ["quality/qc/run"] }), 0);
    assert.ok(!engine.apply(state(), 1).some((e) => e.type === "release"));
    assert.ok(!engine.apply(state(), 2).some((e) => e.type === "release"));
    const third = engine.apply(state(), 3);
    same(find(third, "release"), { type: "release", step: "quality/qc/run", why: "unmet" });
    // and a true in between resets the count
    const other = standingOn("quality/qc/run");
    other.apply(state({ met: ["quality/qc/run"] }), 0);
    other.apply(state(), 1);
    other.apply(state(), 2);
    other.apply(state({ met: ["quality/qc/run"] }), 3);
    assert.ok(!other.apply(state(), 4).some((e) => e.type === "release"));
});

check("Next on an incomplete step records skipped; on a step with no predicate it completes it; it passes over baseline steps", () => {
    const engine = Engine.create(GUIDE, null, {});
    engine.apply(state({ met: ["prep/data/open", "quality/qc/run"] }), 0);
    assert.equal(engine.currentId(), "prep/data/read");
    let fx = engine.event("next", {}, 1);
    same(find(fx, "complete"), { type: "complete", step: "prep/data/read", by: "user" });
    assert.equal(engine.currentId(), "quality/qc/add");
    fx = engine.event("next", {}, 2);
    same(engine.markOf("quality/qc/add"), { s: "skipped", by: "user", at: 2, basis: null });
    assert.ok(opsOf(fx).some((o) => o.op === "mark" && o.s === "skipped" && o.step === "quality/qc/add"));
    assert.equal(engine.currentId(), "quality/qc/check", "run was done before the guide: passed over");
    engine.event("prev", {}, 3);
    assert.equal(engine.currentId(), "quality/qc/run", "Previous visits it");
});

check("a step with no predicate completes on its own client event and not on another", () => {
    const engine = standingOn("quality/qc/look");
    same(engine.event("click", { stepId: "quality/qc/check" }, 1).filter((e) => e.type !== "save"), []);
    same(engine.event("signal", { name: "gating.saved" }, 1).filter((e) => e.type !== "save"), []);
    same(engine.event("input", { stepId: "quality/qc/look" }, 1).filter((e) => e.type !== "save"), []);
    const fx = engine.event("click", { stepId: "quality/qc/look" }, 2);
    same(find(fx, "complete"), { type: "complete", step: "quality/qc/look", by: "action" });
    assert.equal(engine.pendingAt(), null, "a reading step does not move on by itself");
    const gate = standingOn("identity/gating/saved");
    assert.equal(find(gate.event("signal", { name: "gating.saved" }, 5), "complete").step, "identity/gating/saved");
    // and a step with a predicate is the server's to judge
    const run = standingOn("quality/qc/run");
    assert.equal(find(run.event("click", { stepId: "quality/qc/run" }, 1), "complete"), undefined);
});

check("a choice the notebook already made is selected for the user, and switching keeps the other option's marks", () => {
    const engine = Engine.create(GUIDE, null, {});
    const known = { identity: { available: true, options: { gating: { done: false, recommended: true },
                                                             cluster: { done: true, recommended: false } } } };
    const fx = engine.apply(state({ met: ["identity/cluster/add"], stages: known }), 0);
    assert.ok(opsOf(fx).some((o) => o.op === "choose" && o.stage === "identity" && o.option === "cluster"));
    assert.ok(engine.path().includes("identity/cluster/run"));
    assert.ok(!engine.path().includes("identity/gating/gate"));
    engine.event("goto", { stepId: "identity/cluster/run" }, 1);
    const switched = engine.event("choose", { stage: "identity", option: "gating" }, 2);
    assert.ok(opsOf(switched).some((o) => o.op === "choose" && o.option === "gating"));
    assert.equal(engine.currentId(), "identity/gating/gate", "the user moves with the route");
    assert.ok(engine.path().includes("identity/gating/gate") && !engine.path().includes("identity/cluster/run"));
    assert.equal(engine.markOf("identity/cluster/add").s, "done", "the other route's work is kept");
    const outline = engine.outline().find((s) => s.id === "identity");
    assert.equal(outline.choose.chosen, "gating");
    assert.equal(outline.choose.options.find((o) => o.id === "cluster").done, true);
    // unchosen and nothing done: the recommended option is walked, provisionally
    const fresh = Engine.create(GUIDE, null, {});
    fresh.apply(state({ stages: { identity: { options: { gating: { recommended: false }, cluster: { recommended: true } } } } }), 0);
    assert.ok(fresh.path().includes("identity/cluster/add"));
    assert.equal(fresh.outline().find((s) => s.id === "identity").choose.provisional, true);
});

check("a detour from a blocked stage remembers where to come back to, and leaving the detour stage comes back", () => {
    const blocked = { spatial: { available: false, reason: "Needs cell types first.", link_stage: "identity" } };
    const engine = Engine.create(GUIDE, null, {});
    engine.apply(state({ stages: blocked }), 0);
    assert.ok(!engine.path().includes("spatial/distance/add"), "a blocked stage is not walked");
    assert.equal(engine.outline().find((s) => s.id === "spatial").status, "blocked");
    engine.event("goto", { stepId: "spatial/distance/add" }, 1);
    assert.equal(engine.currentId(), "spatial/distance/add", "but it can be visited");
    const fx = engine.event("goto", { stage: "identity" }, 2);
    assert.ok(opsOf(fx).some((o) => o.op === "push" && o.step === "spatial/distance/add"));
    same(engine.stack(), ["spatial/distance/add"]);
    assert.equal(find(fx, "advance").why, "detour");
    assert.equal(engine.stageOf(engine.currentId()), "identity");
    engine.event("choose", { stage: "identity", option: "cluster" }, 3);
    engine.event("goto", { stepId: "identity/cluster/run" }, 4);
    engine.apply(state({ met: ["identity/cluster/run"], stages: blocked }), 5);
    const back = engine.tick(5 + Engine.ADVANCE_MS);
    assert.ok(opsOf(back).some((o) => o.op === "pop"));
    same(find(back, "advance"), { type: "advance", from: "identity/cluster/run", to: "spatial/distance/add", why: "return" });
    same(engine.stack(), []);
});

check("a saved current step is restored when it is still on the path and not done, and recomputed when it is done", () => {
    const progress = { guides: { first: { status: "active", current: "quality/qc/check",
                                          steps: { "prep/data/read": { s: "done", by: "user", at: 1, basis: null } } } } };
    const engine = Engine.create(GUIDE, progress, {});
    const fx = engine.apply(state({ met: ["prep/data/open"] }), 0);
    assert.equal(engine.currentId(), "quality/qc/check");
    assert.equal(find(fx, "advance"), undefined, "nothing to say: it is where it was");
    const done = Engine.create(GUIDE, progress, {});
    done.apply(state({ met: ["prep/data/open", "quality/qc/check"] }), 0);
    assert.equal(done.currentId(), "quality/qc/add", "first step not done");
    const entered = Engine.create(GUIDE, progress, { at: "quality/qc/add" });
    entered.apply(state({ met: ["quality/qc/add"] }), 0);
    assert.equal(entered.currentId(), "quality/qc/run", "a per-cell entry starts at its module's first step not done");
});

check("a binding to a deleted cell is dropped and the current step is recomputed", () => {
    const progress = { guides: { first: { current: "quality/qc/run", bindings: { "quality/qc/run": "c9" } } } };
    const engine = Engine.create(GUIDE, progress, {});
    const fx = engine.apply(state({ met: ["prep/data/open"], cells: { c1: { state: "done" } } }), 0);
    assert.ok(opsOf(fx).some((o) => o.op === "bind" && o.step === "quality/qc/run" && o.cell === null));
    same(find(fx, "advance"), { type: "advance", from: "quality/qc/run", to: "prep/data/read", why: "binding" });
    // and later, while the guide is open
    const live = Engine.create(GUIDE, { guides: { first: { current: "quality/qc/check",
                                                         bindings: { "quality/qc/check": "c2" } } } }, {});
    live.apply(state({ cells: { c2: { state: "done" } } }), 0);
    assert.equal(live.currentId(), "quality/qc/check");
    const gone = live.apply(state({ cells: {} }), 1);
    assert.equal(find(gone, "advance").why, "binding");
    assert.equal(live.currentId(), "prep/data/open");
});

check("the outline gives each stage done, current, outdated, blocked or available, and progress counts the walked path", () => {
    const engine = standingOn("quality/qc/run", {
        base: { met: ["prep/data/open"], stages: { identity: { outdated: true, outdated_reason: "A gate changed." },
                                                   spatial: { available: false, reason: "Needs cell types." } } },
    });
    engine.event("prev", {}, 1);
    engine.event("goto", { stepId: "quality/qc/run" }, 1);
    const outline = engine.outline();
    const status = Object.fromEntries(outline.map((s) => [s.id, s.status]));
    assert.equal(status.quality, "current");
    assert.equal(status.identity, "outdated");
    assert.equal(status.spatial, "blocked");
    assert.equal(outline.find((s) => s.id === "spatial").reason, "Needs cell types.");
    assert.equal(outline.find((s) => s.id === "identity").outdated_reason, "A gate changed.");
    const prep = Engine.create(GUIDE, null, {});
    prep.apply(state({ met: ["prep/data/open"], skip: ["prep/data/read"] }), 0);
    assert.equal(prep.outline().find((s) => s.id === "prep").status, "done", "skip_when counts as done");
    assert.equal(prep.outline().find((s) => s.id === "quality").status, "current");
    same(prep.progressOf(), { done: 2, total: 2 + 4 + 2 + 2 });
    const fx = prep.apply(state({ met: ["prep/data/open"], skip: ["prep/data/read"],
                                  stages: { quality: { outdated: true } } }), 1);
    same(find(fx, "outdated"), { type: "outdated", stages: ["quality"] });
});

check("live slots fill from the server's state, and a slot without a value closes up", () => {
    const engine = Engine.create(GUIDE, null, {});
    engine.apply(state({ live: { "quality/qc/add.label": "QC 1" } }), 0);
    const why = engine.step("spatial/distance/add").text.why;
    assert.equal(engine.fill(why), "Distances from QC 1.");
    engine.apply(state({ live: {} }), 1);
    assert.equal(engine.fill(why), "Distances from.");
    assert.equal(engine.fill("`code` stays"), "`code` stays");
});

check("Finish on the last step says the guide is finished", () => {
    const engine = standingOn("spatial/distance/run");
    assert.equal(engine.path().at(-1), "spatial/distance/run");
    same(types(engine.event("next", {}, 1)).filter((t) => t !== "save"), ["finished"]);
});

if (failures.length) process.exit(1);
