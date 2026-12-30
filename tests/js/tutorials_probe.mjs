/**
 * Guided Tutorials on the page: services/tutorials.js against a stand-in PlexoraGuide and a page with
 * just what it reads (no layout). The engine, card and placement have probes of their own; this holds
 * what tutorials.js adds on top of them.
 *
 * What the user would notice if it broke: a card that says {mod} instead of ⌘ or Ctrl; a step that never
 * moves on when they do the thing it asks, or moves on when they do something else; a tick taken back
 * after they earned it; a tutorial offered twice, over another one, or with offers switched off; and
 * search in the browser that does not find "gate a marker".
 *
 * Run directly: `node tests/js/tutorials_probe.mjs`
 * Prints `ok  <check>` per check held; exit 1 if any did not.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const JS = join(REPO, "plexora", "client", "src", "js");

let failed = 0;
async function check(name, fn) {
    try {
        await fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failed += 1;
        console.log(`FAIL ${name}\n     ${error && error.stack ? error.stack.split("\n").slice(0, 3).join("\n     ") : error}`);
    }
}

// A newcomer by default: offered the tutorials Plexora had when they started.
const NEWCOMER_OFFERS = ["core.getting-started", "core.tool-setup", "core.t", "gating.thresholding"];

function page({ platform = "MacIntel", tutorials = {}, guideSession = null } = {}) {
    const win = new EventTarget();
    const body = new EventTarget();
    const storage = new Map();
    const signals = [];
    const pushes = [];
    let session = guideSession;
    const handlers = {};
    const fakeGuide = {
        provider: (name, impl) => { fakeGuide.registered = impl; },
        host() {}, route() {}, anchors() {},
        on(name, fn) { (handlers[name] = handlers[name] || []).push(fn); },
        resume: () => Promise.resolve(false),
        session: () => session,
        signal: (name, detail) => signals.push({ name, detail }),
        push: (provider, ref, state) => pushes.push(state),
        owns: () => false,
        flush() {},
        prefs: { get: () => Promise.resolve({ auto: true }) },
    };
    const document = {
        body,
        documentElement: { classList: { contains: () => false } },
        readyState: "complete",
        hidden: false,
        scripts: [],
        addEventListener() {}, removeEventListener() {},
        getElementById: () => null,
        querySelector: () => null,
        querySelectorAll: () => [],
        createElement: () => ({ setAttribute() {}, appendChild() {}, addEventListener() {}, classList: { add() {} }, style: {}, dataset: {} }),
    };
    Object.assign(win, {
        window: win, document, navigator: { platform },
        flaskVariables: { datasource: "", tutorials: { auto: true, offered: [], never: [], seen: [], started: [], active: null, existing: false, offers: NEWCOMER_OFFERS, ...tutorials } },
        sessionStorage: { getItem: (k) => (storage.has(k) ? storage.get(k) : null), setItem: (k, v) => storage.set(k, String(v)), removeItem: (k) => storage.delete(k) },
        setTimeout, clearTimeout, setInterval, clearInterval,
        requestAnimationFrame: (fn) => setTimeout(fn, 0),
        CustomEvent, EventTarget, Promise, JSON, Map, Set, Array, Object, String, Number, Boolean, Math, Date, Error, Blob: globalThis.Blob,
        console,
        fetch: async (url) => ({ ok: true, status: 200, json: async () => win._answer(url) }),
        PlexoraGuide: fakeGuide,
        _answer: () => ({}),
    });
    win.globalThis = win;
    const ctx = createContext(win);
    runInContext(readFileSync(join(JS, "services", "tutorials.js"), "utf8"), ctx, { filename: "tutorials.js" });
    return {
        win, body, signals, pushes, handlers, fakeGuide,
        api: win.PlexoraTutorials,
        setSession(next) { session = next; },
    };
}

const resolved = {
    id: "core.t", title: "T", summary: "", version: 1, plan: "p", labels: {}, docs: [], related: [],
    stages: [{ id: "s", title: "S", steps: [
        { id: "s/core.t/a", title: "Press {mod}K", text: { how: "{alt} and {shift}" }, complete: { has_when: false, on: "signal:ev:plexora:thing", event: "plexora:thing", detail: { name: "CD3" } } },
        { id: "s/core.t/b", title: "B", text: {}, complete: { has_when: true, fact: "x.on", on: null } },
        { id: "s/core.t/c", title: "C", text: {}, complete: { has_when: false, on: null, event: "BRUSH_MOVE", detail: {} } },
    ] }],
};

await check("the keys a tutorial names are printed for this keyboard: ⌘ on a Mac, Ctrl elsewhere", async () => {
    for (const [platform, mod, alt] of [["MacIntel", "⌘", "⌥"], ["Win32", "Ctrl", "Alt"]]) {
        const p = page({ platform });
        p.win._answer = (url) => (String(url).includes("tutorials/core.t") ? { guide: resolved, progress: {} } : { tutorials: [] });
        const loaded = await p.fakeGuide.registered.load("app", "core.t");
        const step = loaded.guide.stages[0].steps[0];
        assert.equal(step.title, `Press ${mod}K`);
        assert.equal(step.text.how, `${alt} and ${platform === "MacIntel" ? "⇧" : "Shift"}`);
    }
});

await check("a step waiting for an event completes on that event with that detail, and on nothing else", async () => {
    const p = page();
    p.win._answer = (url) => (String(url).includes("tutorials/core.t") ? { guide: resolved, progress: {} } : { tutorials: [] });
    await p.fakeGuide.registered.load("app", "core.t");
    p.setSession({ provider: "plexora", step: "s/core.t/a", hidden: false });
    p.api._internal.rebridge();
    p.win.dispatchEvent(new CustomEvent("plexora:thing", { detail: { name: "CD8" } }));
    p.win.dispatchEvent(new CustomEvent("plexora:other", { detail: { name: "CD3" } }));
    assert.equal(p.signals.length, 0, "a different marker or another event must not count");
    p.win.dispatchEvent(new CustomEvent("plexora:thing", { detail: { name: "CD3" } }));
    assert.deepEqual(p.signals.map((s) => s.name), ["ev:plexora:thing"]);
});

await check("the listener is only there while its step is current, and a core event is heard on the body", async () => {
    const p = page();
    p.win._answer = (url) => (String(url).includes("tutorials/core.t") ? { guide: resolved, progress: {} } : { tutorials: [] });
    await p.fakeGuide.registered.load("app", "core.t");
    p.setSession({ provider: "plexora", step: "s/core.t/a", hidden: false });
    p.api._internal.rebridge();
    p.setSession({ provider: "plexora", step: "s/core.t/c", hidden: false });
    p.api._internal.rebridge();
    p.win.dispatchEvent(new CustomEvent("plexora:thing", { detail: { name: "CD3" } }));
    assert.equal(p.signals.length, 0, "the old step's event no longer counts");
    p.body.dispatchEvent(new CustomEvent("BRUSH_MOVE", { detail: { name: "CD3" } }));
    assert.deepEqual(p.signals.map((s) => s.name), ["ev:BRUSH_MOVE"]);
});

await check("a fact makes its step met, and a step already marked done stays met when the fact goes", async () => {
    const p = page();
    let on = true;
    p.api.fact("x.on", () => on);
    p.win._answer = (url) => (String(url).includes("tutorials/core.t") ? { guide: resolved, progress: {} } : { tutorials: [] });
    await p.fakeGuide.registered.load("app", "core.t");
    assert.equal(p.api._internal.computeState().steps["s/core.t/b"].met, true);
    on = false;
    assert.equal(p.api._internal.computeState().steps["s/core.t/b"].met, false);
    p.win._answer = (url) => (String(url).includes("tutorials/core.t")
        ? { guide: resolved, progress: { guides: { "core.t": { steps: { "s/core.t/b": { s: "done" } } } } } }
        : { tutorials: [] });
    await p.fakeGuide.registered.load("app", "core.t");
    assert.equal(p.api._internal.computeState().steps["s/core.t/b"].met, true);
    assert.equal(p.api._internal.computeState().steps["s/core.t/a"].met, false, "an event step is never met by state");
});

await check("an offer is made once: not when switched off, offered, turned off, started, or over a running one", async () => {
    const may = (t) => page({ tutorials: t }).api._internal.mayOffer("gating.thresholding");
    assert.equal(may({}), true);
    assert.equal(may({ auto: false }), false);
    assert.equal(may({ offered: ["gating.thresholding"] }), false);
    assert.equal(may({ never: ["gating.thresholding"] }), false);
    assert.equal(may({ started: ["gating.thresholding"] }), false);
    assert.equal(may({ active: "core.getting-started" }), false);
    assert.equal(may({ existing: true }), false, "someone returning is never offered");
    assert.equal(may({ existing: undefined }), false, "no answer is not a newcomer");
    assert.equal(may({ offers: ["core.getting-started"] }), false, "a tutorial added by an update is not offered");
    const p = page();
    p.win.sessionStorage.setItem("plexora:tutorial-offered-here", "1");
    assert.equal(p.api._internal.mayOffer("gating.thresholding"), false, "one offer per page");
});

await check("a tool's compass opens its part of the video in the tool's own words, and Show me how is the caller's", async () => {
    const p = page({ tutorials: { index: { tools: {}, pages: {}, parts: { "x.b": { id: "x.film", start: 82 } } } } });
    const film = { ...resolved, id: "x.film", title: "Film", video: { youtube: "Nd2Mxzo80D4", seconds: 402, start: 0 }, tour: false };
    p.win._answer = (url) => (String(url).includes("tutorials/x.film") ? { guide: film } : { tutorials: [] });
    let card = null;
    p.win.PlexoraTutorialAbout = { show: async (c) => { card = c; return "start"; } };
    assert.deepEqual({ ...p.api.part("x.b") }, { id: "x.film", start: 82 });
    assert.equal(p.api.part("x.none"), null);
    assert.equal(await p.api.openPart("x.none", {}), false);
    let started = 0;
    await p.api.openPart("x.b", { title: "B", purpose: "What B does.", onStart: () => { started += 1; } });
    assert.equal(card.title, "B");
    assert.equal(card.about.purpose, "What B does.");
    assert.equal(card.video.start, 82);
    assert.equal(card.tour, true);
    assert.equal(started, 1);
    await p.api.openPart("x.b", { title: "B" });
    assert.equal(card.tour, false, "no guide of its own: no Show me how");
});

await check("the browser's search finds a tutorial by the user's own words, best match first", async () => {
    const win = { document: {} };
    win.window = win;
    const ctx = createContext(win);
    runInContext(readFileSync(join(JS, "views", "tutorialBrowser.js"), "utf8"), ctx);
    const score = win.PlexoraTutorialBrowser._score;
    const gate = { title: "Gate a marker", summary: "Set a threshold per marker.", questions: ["How do I gate a marker?"], owner: "gating" };
    const fig = { title: "Make a figure", summary: "Panels and scale bars.", questions: [], owner: "figure_builder" };
    assert.ok(score(gate, "how do I gate this marker") > score(fig, "how do I gate this marker"));
    assert.equal(score(fig, "gate"), 0);
    assert.ok(score(fig, "figures") > 0, "plurals match");
    assert.equal(score(gate, ""), 1);
});

process.exit(failed ? 1 : 0);
