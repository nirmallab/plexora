/**
 * The guide on a page: views/guideOverlay.js driven by services/guide.js,
 * over a small DOM with real event propagation, focus, rectangles and
 * computed styles (the four shipped scripts, loaded in base.html's order).
 *
 * What the user would notice if it broke: the ring losing a target the host
 * re-rendered, a ring floating over a panel the target scrolled out of, the
 * page's shortcuts firing while typing in the card, Escape taken from the
 * page's own menus, focus jumping when the step changes, a card drawn over a
 * modal dialog, markup in a guide's text becoming elements, and a guide that
 * does not come back after a page load.
 *
 * Run directly: `node tests/js/guide_overlay_probe.mjs`
 * Prints `ok  <check>` per check held; exit 1 if any did not.
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import assert from "node:assert/strict";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const JS = join(REPO, "plexora", "client", "src", "js");
const SCRIPTS = [
    join(JS, "services", "guideEngine.js"),
    join(JS, "services", "guidePlacement.js"),
    join(JS, "views", "guideOverlay.js"),
    join(JS, "services", "guide.js"),
];

// -- a DOM small enough to read ----------------------------------------------------

function matchesSimple(node, simple) {
    if (!node || node.nodeType !== 1) return false;
    const parts = simple.match(/^[a-z0-9-]+|\.[\w-]+|#[\w-]+|\[[^\]]+\]|:[\w-]+/gi) || [];
    return parts.every((part) => {
        if (part.startsWith(".")) return node.classList.contains(part.slice(1));
        if (part.startsWith("#")) return node.id === part.slice(1);
        if (part === ":modal") return Boolean(node._modal) && node.getAttribute("open") !== null;
        if (part.startsWith(":")) throw new Error(`unsupported pseudo ${part}`);
        if (part.startsWith("[")) {
            const [, name, value] = part.match(/^\[([\w-]+)(?:="([^"]*)")?\]$/);
            const have = node.getAttribute(name);
            return value === undefined ? have !== null : have === value;
        }
        return node.tagName.toLowerCase() === part.toLowerCase();
    });
}

function matches(node, selector) {
    return selector.split(",").some((one) => {
        const chain = one.trim().split(/\s+/);
        if (!matchesSimple(node, chain.at(-1))) return false;
        let at = node.parentNode;
        for (let i = chain.length - 2; i >= 0; i -= 1) {
            while (at && !matchesSimple(at, chain[i])) at = at.parentNode;
            if (!at) return false;
            at = at.parentNode;
        }
        return true;
    });
}

function makeWorld(sessionData = new Map()) {
    let focused = null;
    let now = 1000;
    const timers = [];
    let timerId = 0;
    let frames = [];
    const observers = [];

    function listen(node, type, fn, opts) {
        const capture = opts === true || Boolean(opts && opts.capture);
        node._listeners.push({ type, fn, capture });
    }

    function unlisten(node, type, fn, opts) {
        const capture = opts === true || Boolean(opts && opts.capture);
        node._listeners = node._listeners.filter((l) => !(l.type === type && l.fn === fn && l.capture === capture));
    }

    function dispatch(target, init) {
        let stopped = false;
        const event = {
            bubbles: true, defaultPrevented: false, button: 0, ...init, target,
            preventDefault() { this.defaultPrevented = true; },
            stopPropagation() { stopped = true; },
        };
        const path = [];
        for (let at = target; at; at = at.parentNode) path.unshift(at);
        const run = (node, capture) => {
            for (const l of node._listeners.slice()) {
                if (l.type === event.type && l.capture === capture) {
                    event.currentTarget = node;
                    l.fn(event);
                }
            }
        };
        for (const node of path.slice(0, -1)) { run(node, true); if (stopped) return event; }
        run(target, true);
        if (!stopped) run(target, false);
        if (event.bubbles) {
            for (const node of path.slice(0, -1).reverse()) { if (stopped) break; run(node, false); }
        }
        return event;
    }

    function text(value) {
        return { nodeType: 3, textContent: String(value), parentNode: null, _listeners: [] };
    }

    function element(tag) {
        const classes = new Set();
        const attributes = new Map();
        const style = {
            setProperty(name, value) { this[name] = value; },
            removeProperty(name) { delete this[name]; },
        };
        const node = {
            nodeType: 1, tagName: String(tag).toUpperCase(), childNodes: [], parentNode: null,
            dataset: {}, style, hidden: false, disabled: false, type: "", title: "", tabIndex: 0,
            href: "", target: "", rel: "", _listeners: [], _rect: null, _style: {}, _modal: false,
            scrolledIntoView: 0,
            get children() { return node.childNodes.filter((c) => c.nodeType === 1); },
            get id() { return attributes.get("id") || ""; },
            set id(value) { attributes.set("id", String(value)); },
            get className() { return [...classes].join(" "); },
            set className(value) {
                classes.clear();
                String(value).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c));
            },
            classList: {
                add: (...names) => names.forEach((n) => classes.add(n)),
                remove: (...names) => names.forEach((n) => classes.delete(n)),
                contains: (name) => classes.has(name),
                toggle: (name, on) => {
                    const want = on === undefined ? !classes.has(name) : Boolean(on);
                    if (want) classes.add(name); else classes.delete(name);
                    return want;
                },
            },
            get textContent() { return node.childNodes.map((c) => c.textContent).join(""); },
            set textContent(value) {
                node.childNodes.forEach((c) => { c.parentNode = null; });
                node.childNodes = value === null || value === undefined || value === "" ? [] : [text(value)];
                node.childNodes.forEach((c) => { c.parentNode = node; });
            },
            get isConnected() {
                for (let at = node; at; at = at.parentNode) if (at === doc) return true;
                return false;
            },
            get offsetWidth() { return node._rect ? node._rect.width : 0; },
            get offsetHeight() { return node._rect ? node._rect.height : 0; },
            setAttribute(name, value) {
                if (name === "class") node.className = value;
                else if (name.startsWith("data-")) {
                    node.dataset[name.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase())] = String(value);
                } else attributes.set(name, String(value));
            },
            getAttribute(name) {
                if (name === "class") return node.className;
                if (name.startsWith("data-")) {
                    const key = name.slice(5).replace(/-(\w)/g, (_, c) => c.toUpperCase());
                    return key in node.dataset ? String(node.dataset[key]) : null;
                }
                return attributes.has(name) ? attributes.get(name) : null;
            },
            removeAttribute(name) { attributes.delete(name); },
            appendChild(child) {
                if (child.parentNode) child.parentNode.removeChild(child);
                child.parentNode = node;
                node.childNodes.push(child);
                return child;
            },
            append(...items) { items.forEach((item) => node.appendChild(typeof item === "string" ? text(item) : item)); },
            removeChild(child) {
                node.childNodes = node.childNodes.filter((c) => c !== child);
                child.parentNode = null;
                return child;
            },
            replaceChildren(...items) {
                [...node.childNodes].forEach((c) => node.removeChild(c));
                items.forEach((item) => node.appendChild(item));
            },
            remove() { if (node.parentNode) node.parentNode.removeChild(node); },
            contains(other) {
                for (let at = other; at; at = at.parentNode) if (at === node) return true;
                return false;
            },
            matches: (selector) => matches(node, selector),
            closest(selector) {
                for (let at = node; at && at.nodeType === 1; at = at.parentNode) if (matches(at, selector)) return at;
                return null;
            },
            querySelectorAll(selector) {
                const out = [];
                const walk = (at) => at.children.forEach((child) => {
                    if (matches(child, selector)) out.push(child);
                    walk(child);
                });
                walk(node);
                return out;
            },
            querySelector(selector) { return node.querySelectorAll(selector)[0] || null; },
            addEventListener(type, fn, opts) { listen(node, type, fn, opts); },
            removeEventListener(type, fn, opts) { unlisten(node, type, fn, opts); },
            getBoundingClientRect() {
                const r = node._rect || { left: 0, top: 0, width: 0, height: 0 };
                return { ...r, right: r.left + r.width, bottom: r.top + r.height };
            },
            focus() {
                if (focused === node) return;
                const from = focused;
                focused = node;
                dispatch(node, { type: "focusin", relatedTarget: from });
            },
            blur() { if (focused === node) focused = null; },
            scrollIntoView() { node.scrolledIntoView += 1; },
            setPointerCapture() {},
        };
        return node;
    }

    const doc = { nodeType: 9, parentNode: null, _listeners: [] };
    const html = element("html");
    const body = element("body");
    html.appendChild(body);
    html.parentNode = doc;
    Object.assign(doc, {
        documentElement: html,
        body,
        createElement: (tag) => element(tag),
        createTextNode: (value) => text(value),
        querySelector: (selector) => html.querySelector(selector),
        querySelectorAll: (selector) => html.querySelectorAll(selector),
        getElementById: (id) => html.querySelector(`#${id}`),
        addEventListener: (type, fn, opts) => listen(doc, type, fn, opts),
        removeEventListener: (type, fn, opts) => unlisten(doc, type, fn, opts),
    });
    Object.defineProperty(doc, "activeElement", { get: () => focused || body });

    const win = {
        document: doc,
        innerWidth: 1200,
        innerHeight: 800,
        console,
        _listeners: [],
        sessionStorage: {
            getItem: (key) => (sessionData.has(key) ? sessionData.get(key) : null),
            setItem: (key, value) => sessionData.set(key, String(value)),
            removeItem: (key) => sessionData.delete(key),
        },
        getComputedStyle: (node) => ({
            position: "static", overflow: "visible", overflowX: "visible", overflowY: "visible",
            display: node.hidden ? "none" : "block", visibility: "visible", ...(node._style || {}),
        }),
        matchMedia: () => ({ matches: false, addEventListener() {} }),
        setTimeout: (fn, ms = 0) => { timerId += 1; timers.push({ id: timerId, at: now + ms, fn }); return timerId; },
        clearTimeout: (id) => { const i = timers.findIndex((t) => t.id === id); if (i >= 0) timers.splice(i, 1); },
        requestAnimationFrame: (fn) => { frames.push(fn); return frames.length; },
        ResizeObserver: class { observe() {} unobserve() {} disconnect() {} },
        MutationObserver: class {
            constructor(callback) { this.callback = callback; this.live = false; observers.push(this); }
            observe(target) { this.target = target; this.live = true; }
            disconnect() { this.live = false; }
        },
        fetch: () => Promise.resolve({ ok: true, json: () => Promise.resolve({ auto: true }) }),
        addEventListener: (type, fn, opts) => listen(win, type, fn, opts),
        removeEventListener: (type, fn, opts) => unlisten(win, type, fn, opts),
    };
    win.window = win;
    const context = createContext(win);
    for (const path of SCRIPTS) runInContext(readFileSync(path, "utf8"), context, { filename: path });
    const Guide = win.PlexoraGuide;
    Guide._clock.now = () => now;

    return {
        win, doc, body, element, dispatch, Guide,
        el(tag, attrs = {}, parent = body) {
            const node = element(tag);
            for (const [key, value] of Object.entries(attrs)) {
                if (key === "rect") node._rect = value;
                else if (key === "style") node._style = value;
                else node.setAttribute(key, value);
            }
            parent.appendChild(node);
            return node;
        },
        frames(limit = 60) {
            for (let i = 0; i < limit && frames.length; i += 1) {
                const batch = frames;
                frames = [];
                batch.forEach((fn) => fn(now));
            }
        },
        async advance(ms) {
            const until = now + ms;
            for (;;) {
                timers.sort((a, b) => a.at - b.at);
                const next = timers[0];
                if (!next || next.at > until) break;
                timers.shift();
                now = next.at;
                next.fn();
                await settle();
            }
            now = until;
        },
        mutate(records) {
            for (const o of observers) if (o.live) o.callback(records || [{ target: o.target }]);
        },
        get focused() { return doc.activeElement; },
    };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

const failures = [];
async function check(name, fn) {
    try {
        await fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failures.push(name);
        console.log(`FAIL  ${name}\n      ${String(error && error.stack || error).split("\n").join("\n      ")}`);
    }
}

// -- a guide and a host --------------------------------------------------------------

const TEXT = { why: "", how: "", look: "", next: "", more: "", done: "", outdated: "" };
const GUIDE = {
    id: "g1", title: "First analysis", summary: "", version: 1, docs: [],
    stages: [{
        id: "quality", title: "Quality", optional: false, requires: [], choose: null,
        steps: [
            { id: "quality/qc/run", title: "Run the check", host: "nb", target: { anchor: "run", guide: "nb.run" },
              text: { ...TEXT, why: "Flags cells <img src=x onerror=alert(1)> where none should be.",
                      how: "Press **Run**, then read `qc_flag`.\n\n- the edge\n- folds", more: "Deeper." },
              complete: { has_when: false, on: "click", skip_when: false }, advance: "auto", prefer: "right",
              docs: [{ label: "API", url: "https://pro.scimap.xyz/api/pp/qc/" },
                     { label: "Bad", url: "javascript:alert(1)" }] },
            { id: "quality/qc/look", title: "Look at the flags", host: "nb", target: { guide: "nb.plot" },
              text: { ...TEXT }, complete: { has_when: false, on: "manual", skip_when: false },
              advance: "manual", prefer: null, docs: [] },
            { id: "quality/qc/next", title: "What next", host: "nb", target: null, text: { ...TEXT },
              complete: { has_when: false, on: null, skip_when: false }, advance: "manual", prefer: null, docs: [] },
        ],
    }],
};
const STATE = { rev: 1, guide: "g1", facts: { mode: "imaging" }, steps: {}, stages: {}, cells: {}, bindings: {}, live: {} };

async function boot(world) {
    const { Guide, el } = world;
    const root = el("div", { class: "nb-root", rect: { left: 0, top: 0, width: 1200, height: 800 } });
    const run = el("button", { "data-guide": "nb.run", rect: { left: 100, top: 100, width: 80, height: 28 } }, root);
    const plot = el("div", { "data-guide": "nb.plot", rect: { left: 100, top: 300, width: 400, height: 200 } }, root);
    const outside = el("input", { id: "outside", rect: { left: 900, top: 20, width: 200, height: 24 } }, root);
    const saved = [];
    Guide.host("nb", { active: () => true, mount: () => root, root: () => root, obstacles: () => [],
                       insets: () => ({ top: 0, right: 0, bottom: 0, left: 0 }), z: 1150 });
    Guide.provider("nb-provider", {
        load: async () => ({ guide: GUIDE, state: STATE, progress: { rev: 1, active: "g1", hidden: false, guides: {} } }),
        save: async (ref, ops) => { saved.push(...ops); return { progress: {} }; },
        state: async () => STATE,
    });
    return { root, run, plot, outside, saved };
}

const card = (world) => world.doc.querySelector(".plx-guide-card");
const ring = (world) => world.doc.querySelector(".plx-guide-ring");
const button = (world, action) => card(world).querySelectorAll("[data-action]")
    .find((n) => n.dataset.action === action && !n.hidden);

const world = makeWorld();
const page = await boot(world);

await check("start draws the card inside the host's mount and rings the target", async () => {
    assert.equal(await world.Guide.start("nb-provider", "nb-1", "g1"), true);
    world.frames();
    const c = card(world);
    assert.ok(c && !c.hidden, "the card is up");
    assert.ok(page.root.contains(c), "inside the host's root, so its tokens apply");
    assert.equal(c.getAttribute("role"), "region");
    assert.equal(c.getAttribute("aria-label"), "Guided analysis");
    const r = ring(world);
    assert.equal(r.hidden, false);
    assert.equal(r.style.transform, "translate(96px, 96px)");
    assert.equal(r.style.width, "88px");
    assert.equal(world.doc.querySelector(".plx-guide-layer").style["--plx-guide-z"], "1150");
    assert.equal(world.Guide.session().step, "quality/qc/run");
});

await check("step text is drawn as text: markup in a guide never becomes an element, and only web links are links", async () => {
    const c = card(world);
    assert.equal(c.querySelectorAll("img").length, 0);
    assert.ok(c.textContent.includes("<img src=x onerror=alert(1)>"), "shown as the characters it is");
    assert.equal(c.querySelector("strong").textContent, "Run");
    assert.equal(c.querySelector("code").textContent, "qc_flag");
    assert.equal(c.querySelectorAll("li").length, 2);
    const links = c.querySelectorAll("a");
    assert.equal(links.length, 1);
    assert.equal(links[0].href, "https://pro.scimap.xyz/api/pp/qc/");
    assert.equal(links[0].rel, "noopener");
});

await check("a target the host re-rendered is found again on the next tick", async () => {
    page.run.remove();
    page.run = world.el("button", { "data-guide": "nb.run", rect: { left: 300, top: 140, width: 90, height: 30 } }, page.root);
    world.mutate([{ target: page.root }]);
    world.frames();
    assert.equal(ring(world).style.transform, "translate(296px, 136px)");
    assert.equal(ring(world).style.width, "98px");
});

await check("a target scrolled out of its panel hides the ring, and the card offers Show me", async () => {
    const scroller = world.el("div", { rect: { left: 0, top: 0, width: 1200, height: 400 }, style: { overflowY: "auto" } }, page.root);
    page.run.remove();
    page.run = world.el("button", { "data-guide": "nb.run", rect: { left: 300, top: 600, width: 90, height: 30 } }, scroller);
    world.dispatch(page.run, { type: "scroll" });
    world.win._listeners.filter((l) => l.type === "scroll").forEach((l) => l.fn({ type: "scroll" }));
    world.frames();
    assert.equal(ring(world).hidden, true);
    const row = card(world).querySelector(".plx-guide-notice.is-offscreen");
    assert.equal(row.hidden, false);
    world.dispatch(row.querySelector("[data-action]"), { type: "click" });
    await settle();
    assert.equal(page.run.scrolledIntoView, 1, "Show me brings it into view");
    page.run._rect = { left: 300, top: 200, width: 90, height: 30 };
    world.frames();
    assert.equal(ring(world).hidden, false);
    assert.equal(card(world).querySelector(".plx-guide-notice.is-offscreen").hidden, true);
});

await check("keys pressed in the card stay in the card; the page's shortcuts do not see them", async () => {
    let heard = 0;
    world.doc.addEventListener("keydown", () => { heard += 1; });
    world.dispatch(button(world, "next"), { type: "keydown", key: "d" });
    world.dispatch(button(world, "next"), { type: "keydown", key: "z" });
    assert.equal(heard, 0);
    world.dispatch(page.outside, { type: "keydown", key: "d" });
    assert.equal(heard, 1, "outside the card the page hears them");
});

await check("Escape outside the card is left to the page; inside, it hides the card and gives focus back", async () => {
    page.outside.focus();
    world.dispatch(page.outside, { type: "keydown", key: "Escape" });
    assert.equal(card(world).hidden, false, "no global Escape listener");
    button(world, "next").focus();
    world.dispatch(button(world, "next"), { type: "keydown", key: "Escape" });
    assert.equal(card(world).hidden, true);
    assert.equal(world.focused, page.outside, "focus went back where it came from");
    world.frames();
    const pill = world.doc.querySelector(".plx-guide-pill");
    assert.equal(pill.hidden, false);
    assert.equal(pill.textContent, "Guide · Quality 1/3");
    assert.equal(world.Guide.session().hidden, true);
    await world.advance(300);
    assert.ok(page.saved.some((op) => op.op === "hide" && op.hidden === true));
    world.dispatch(pill, { type: "click" });
    world.frames();
    assert.equal(card(world).hidden, false);
    assert.equal(pill.hidden, true);
});

await check("a click on the target completes its step, and focus stays where it is when the step changes", async () => {
    page.outside.focus();
    world.dispatch(page.run, { type: "click" });
    assert.equal(world.Guide.snapshot().done.includes("quality/qc/run"), true);
    await world.advance(1000);
    world.frames();
    assert.equal(world.Guide.session().step, "quality/qc/look", "moved on after the tick mark");
    assert.equal(world.focused, page.outside, "the step change took no focus");
    assert.ok(page.saved.some((op) => op.op === "mark" && op.step === "quality/qc/run" && op.by === "action"));
    assert.ok(world.doc.querySelector(".plx-guide-live").textContent.startsWith("Step 2 of 3"));
    assert.equal(ring(world).style.transform, "translate(96px, 296px)");
});

await check("pressing Next in the card keeps focus in the card", async () => {
    button(world, "next").focus();
    world.dispatch(button(world, "next"), { type: "click" });
    world.frames();
    assert.equal(world.Guide.session().step, "quality/qc/next");
    assert.ok(card(world).contains(world.focused), "still in the card");
    assert.equal(world.focused.dataset.action, "next");
    assert.equal(button(world, "next").textContent, "Finish");
    page.outside.focus();
});

await check("under a modal dialog the card stands down, and comes back when it closes", async () => {
    world.Guide.goto("quality/qc/look");
    world.frames();
    const layer = world.doc.querySelector(".plx-guide-layer");
    const dialog = world.el("dialog", { open: "", rect: { left: 300, top: 200, width: 600, height: 400 } });
    dialog._modal = true;
    world.win._listeners.filter((l) => l.type === "resize").forEach((l) => l.fn({ type: "resize" }));
    world.frames();
    assert.ok(layer.classList.contains("is-standing-down"));
    dialog.remove();
    world.win._listeners.filter((l) => l.type === "resize").forEach((l) => l.fn({ type: "resize" }));
    world.frames();
    assert.ok(!layer.classList.contains("is-standing-down"));
    assert.equal(card(world).hidden, false);
});

await check("a server state that changes nothing on the card leaves it as it is: an open More stays open", async () => {
    world.Guide.goto("quality/qc/run");
    world.frames();
    const more = card(world).querySelector(".plx-guide-more");
    more.open = true;
    assert.equal(world.Guide.push("nb-provider", "nb-1", { ...STATE, rev: 2 }), true);
    world.frames();
    assert.equal(card(world).querySelector(".plx-guide-more"), more, "not redrawn");
    assert.equal(more.open, true);
    assert.equal(world.Guide.push("nb-provider", "other-notebook", STATE), false, "another notebook's state is ignored");
    world.Guide.goto("quality/qc/look");
    world.frames();
});

await check("the session note survives a page load, and resume() opens the guide on the same step", async () => {
    world.Guide.flush();
    const note = JSON.parse(world.win.sessionStorage.getItem("plexora:guide-session"));
    assert.equal(note.step, "quality/qc/look");
    assert.equal(note.guide, "g1");
    const shared = new Map([["plexora:guide-session", JSON.stringify(note)]]);
    const next = makeWorld(shared);
    const again = await boot(next);
    // the provider's saved progress says where it was
    next.Guide.provider("nb-provider", {
        load: async () => ({ guide: GUIDE, state: STATE,
                             progress: { rev: 2, active: "g1", hidden: false,
                                         guides: { g1: { status: "active", current: "quality/qc/look", steps: {
                                             "quality/qc/run": { s: "done", by: "action", at: 1, basis: null } } } } } }),
        save: async (ref, ops) => { again.saved.push(...ops); return { progress: {} }; },
        state: async () => STATE,
    });
    assert.equal(await next.Guide.resume(), true);
    next.frames();
    assert.equal(next.Guide.session().step, "quality/qc/look");
    assert.equal(card(next).hidden, false);
    assert.ok(!again.saved.some((op) => op.op === "start"), "a resume is not a new start");
    next.Guide.exit();
    assert.equal(next.win.sessionStorage.getItem("plexora:guide-session"), null);
    assert.equal(card(next).hidden, true);
});

if (failures.length) process.exit(1);
