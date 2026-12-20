/**
 * The drawing tools' bar on the image: core's services/drawToolbar.js, driven
 * the way the ROI panel's controller drives it, with the REAL RoiInteraction
 * behind it -- and with the QC panel's extra, the category, and Done.
 *
 * What is pinned is what fails quietly -- a bar that renders and is wrong:
 *
 *   - built only when first shown, over the image, gone again when hidden;
 *   - a tool button reporting its tool, the tool in hand lit, and the ones
 *     that cannot be picked disabled -- but never the one in hand, or the wand
 *     could not be clicked to fold its options away;
 *   - the wand opening magic select's TOOLS (how a mark is made: Click, Box,
 *     Lasso, Polygon, Paint -- one radiogroup, nothing else) out of the bar
 *     beside it, in the ROI tool's Box, and a second click folding them
 *     back, to whatever was in hand before (nothing, on a fresh panel);
 *     folded away, they are inert, out of the tab order;
 *   - a tool on the bar becoming magic select's tool;
 *   - the MODES (what a mark does) as a separate strip of words -- "Add",
 *     "Extend", "Subtract" (the ROI in their tooltip) -- under the bar (or in the owner's
 *     `modeHost`), shown only while the drawer is open; with no target, Extend
 *     and Subtract aria-disabled and deaf to clicks; a mode
 *     clicked becoming magic select's mode;
 *   - a magicBars() handle speaking only for its owner; busy on the wand;
 *   - each button's name under the bar, never a system tooltip;
 *   - options opened before the bar is on screen (a panel shown again with
 *     magic select in hand) out from the first frame;
 *   - the QC owner's category before the tools and Done after the drawer;
 *   - Done as a word, calling its owner; its note under the bar ("ROIs
 *     saved") with a tick and gone by itself, "Saving…" with none that stays,
 *     a warning with none, and a tool's name taking the note's place.
 *
 * A DOM no wider than what drawToolbar.js touches; layout is not measured here
 * (every rect is empty, so `anchor` stands down) -- that is the browser's.
 *
 * Run directly: `node tests/js/draw_toolbar_probe.mjs`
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

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.children = [];
        this.parentNode = null;
        this.className = "";
        this.id = "";
        this.dataset = {};
        this.attributes = new Map();
        this.listeners = new Map();
        this.hidden = false;
        this.disabled = false;
        this.inert = false;
        this.title = "";
        this.type = "";
        this.textContent = "";
        this.style = { setProperty: (key, value) => { this.style[key] = value; } };
        const element = this;
        this.classList = {
            names: () => element.className.split(/\s+/).filter(Boolean),
            contains: (name) => element.classList.names().includes(name),
            add: (name) => {
                if (!element.classList.contains(name)) element.className += ` ${name}`;
            },
            remove: (name) => {
                element.className = element.classList.names().filter((n) => n !== name).join(" ");
            },
            toggle: (name, on = !element.classList.contains(name)) => {
                if (on) element.classList.add(name);
                else element.classList.remove(name);
                return on;
            },
        };
    }

    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }

    appendChild(child) {
        child.remove();
        child.parentNode = this;
        this.children.push(child);
        return child;
    }

    append(...children) { for (const child of children) this.appendChild(child); }

    remove() {
        if (!this.parentNode) return;
        this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
        this.parentNode = null;
    }

    addEventListener(name, fn) {
        if (!this.listeners.has(name)) this.listeners.set(name, []);
        this.listeners.get(name).push(fn);
    }

    /** A click as the browser delivers it: the target first, then up. */
    click() {
        if (this.disabled) return;
        const event = { type: "click", target: this, stopPropagation: () => { event.stopped = true; } };
        for (let node = this; node && !event.stopped; node = node.parentNode) {
            for (const fn of node.listeners.get("click") || []) fn(event);
        }
    }

    getBoundingClientRect() { return { left: 0, top: 0, right: 0, bottom: 0, width: 0, height: 0 }; }

    find(test) {
        if (test(this)) return this;
        for (const child of this.children) {
            const hit = child.find(test);
            if (hit) return hit;
        }
        return null;
    }
}

const wrapper = new FakeElement("div");
wrapper.id = "openseadragon_wrapper";

const timers = [];
const window = {
    addEventListener() {}, removeEventListener() {}, dispatchEvent() {},
    PlexoraToolLoader: null,
};
const document = {
    activeElement: null,
    createElement: (tag) => new FakeElement(tag),
    getElementById: (id) => wrapper.find((node) => node.id === id),
    querySelector: () => null,
    addEventListener() {}, removeEventListener() {},
};
const ctx = createContext({
    Math, Object, Array, Number, String, Boolean, JSON, Set, Map, Date, Infinity,
    console, Promise, RegExp,
    // Recorded, never run by themselves: a check that wants one runs it (Done's note going).
    setTimeout: (fn) => { timers.push(fn); return timers.length; }, clearTimeout: () => {},
    requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
    document, window,
});
runInContext(readFileSync(join(STATIC, "roiGeometry.js"), "utf8"), ctx);
runInContext(readFileSync(join(STATIC, "roiTools.js"), "utf8")
             + "\n;globalThis.__Tools = RoiInteraction;", ctx, { filename: "roiTools.js" });
runInContext(readFileSync(join(SERVICES, "drawToolbar.js"), "utf8")
             + "\n;globalThis.__Toolbar = PlexoraDrawBar;", ctx, { filename: "drawToolbar.js" });

const failures = [];
function check(name, fn) {
    try {
        fn();
        console.log(`ok  ${name}`);
    } catch (error) {
        failures.push(name);
        console.log(`FAIL  ${name}\n      ${String(error && error.message || error).split("\n").join("\n      ")}`);
    }
}

/** The panel's wiring (RoiSidebarController's constructor), on a fresh tool. */
function panel() {
    const store = {
        editable: true, selected: null, selectionId: null,
        activeCategory: { id: "c" },
        changed() {}, feature: () => null,
    };
    const renderer = { draft: null, schedule() {}, invalidate() {}, setEnabled() {} };
    const tools = new ctx.__Tools({ viewer: { viewer: null }, config: { width: 100, height: 100 } },
                                  store, renderer);
    tools.armed = true;
    const picked = [];
    let done = 0;
    const toolbar = new ctx.__Toolbar({
        id: "roi_toolbar", buttonId: "roi_tool", label: "ROI tools",
        tools: [{ id: "select", icon: "fas fa-hand", label: "Select" }, ...ctx.__Toolbar.TOOLS],
        onTool: (tool) => {
            picked.push(tool);
            if (tool === "magic") tools.toggleMagic();
            else tools.setTool(tool);
        },
        onDone: () => { done += 1; tools.setTool("select"); },
    });
    tools.magicBars = toolbar.magicBars();
    tools.onBusy = (busy) => toolbar.setBusy(busy);
    return { tools, toolbar, picked, done: () => done };
}

const button = (toolbar, tool) => toolbar.buttons[tool];
const pressed = (toolbar) => Object.keys(toolbar.buttons)
    .filter((tool) => button(toolbar, tool).getAttribute("aria-pressed") === "true");

check("the bar is built when first shown, over the image, with five tools and none lit", () => {
    const { toolbar } = panel();
    assert.equal(toolbar.root, null);
    toolbar.show();
    assert.equal(toolbar.root.parentNode, wrapper);
    assert.equal(toolbar.root.id, "roi_toolbar");
    assert.deepEqual(Object.keys(toolbar.buttons), ["select", "polygon", "freehand", "rectangle", "magic"]);
    assert.deepEqual(Object.values(toolbar.buttons).map((b) => b.id),
        ["roi_tool_select", "roi_tool_polygon", "roi_tool_freehand", "roi_tool_rectangle",
         "roi_tool_magic"]);
    assert.deepEqual(pressed(toolbar), []);
    toolbar.hide();
});

check("hidden, it leaves the image", () => {
    const { toolbar } = panel();
    toolbar.show();
    toolbar.hide();
    assert.equal(toolbar.root.parentNode, null);
    assert.equal(wrapper.children.length, 0);
});

check("a tool button picks its tool, and the bar lights it", () => {
    const { tools, toolbar, picked } = panel();
    toolbar.show();
    button(toolbar, "polygon").click();
    assert.deepEqual(picked, ["polygon"]);
    assert.equal(tools.tool, "polygon");
    toolbar.render(tools.tool);
    assert.deepEqual(pressed(toolbar), ["polygon"]);
    assert.equal(button(toolbar, "polygon").classList.contains("is-active"), true);
    toolbar.hide();
});

check("what cannot be picked is disabled, but never the tool in hand", () => {
    const { toolbar } = panel();
    toolbar.show();
    toolbar.render("magic", () => true);
    assert.equal(button(toolbar, "magic").disabled, false);
    for (const tool of ["select", "polygon", "freehand", "rectangle"]) {
        assert.equal(button(toolbar, tool).disabled, true, tool);
    }
    toolbar.render(null, (tool) => tool !== "select");
    assert.equal(button(toolbar, "select").disabled, false);
    assert.equal(button(toolbar, "magic").disabled, true);
    toolbar.hide();
});

check("the wand opens magic select's options out of the bar, in Box", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    assert.equal(toolbar.drawer.inert, true);
    button(toolbar, "magic").click();
    assert.equal(tools.tool, "magic");
    assert.equal(toolbar.root.classList.contains("is-magic"), true);
    assert.equal(toolbar.drawer.inert, false);
    assert.equal(toolbar.drawer.getAttribute("aria-hidden"), "false");
    assert.equal(button(toolbar, "magic").getAttribute("aria-expanded"), "true");
    assert.equal(toolbar.magicToolButtons.box.getAttribute("aria-checked"), "true");
    assert.equal(toolbar.modeButtons.new.getAttribute("aria-checked"), "true");
    assert.equal(tools.magicBar.isShown(), true);
    toolbar.hide();
});

check("beside the wand are only the tools: how a mark is made", () => {
    const { toolbar } = panel();
    toolbar.show();
    const group = toolbar.drawerInner.find((n) => n.getAttribute("role") === "radiogroup");
    assert.equal(group.getAttribute("aria-label"), "How a mark is made");
    const ids = group.children.map((b) => b.dataset.magicTool);
    assert.deepEqual(ids, ["click", "box", "lasso", "polygon", "paint"]);
    assert.ok(group.children.every((b) => b.classList.contains("plx-draw-bar-mode")
        && b.getAttribute("role") === "radio"));
    assert.equal(toolbar.drawer.find((n) => n.classList.contains("plx-magic-mode")), null,
                 "no mode in the drawer");
    toolbar.hide();
});

check("a tool on the bar is magic select's tool", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    toolbar.magicToolButtons.lasso.click();
    assert.equal(tools.magicTool, "lasso");
    assert.equal(toolbar.magicToolButtons.lasso.getAttribute("aria-checked"), "true");
    assert.equal(toolbar.magicToolButtons.box.getAttribute("aria-checked"), "false");
    assert.equal(toolbar.root.dataset.magicTool, "lasso");
    toolbar.hide();
});

check("the modes are a strip of words under the bar, shown while the drawer is open", () => {
    const { toolbar } = panel();
    toolbar.show();
    const strip = toolbar.modeStrip;
    assert.equal(strip.parentNode, toolbar.root);
    assert.equal(strip.getAttribute("role"), "radiogroup");
    assert.equal(strip.hidden, true, "folded: no strip");
    assert.equal(toolbar.root.classList.contains("has-mode-strip"), false);
    button(toolbar, "magic").click();
    assert.equal(strip.hidden, false);
    assert.equal(strip.classList.contains("is-under-bar"), true);
    assert.equal(toolbar.root.classList.contains("has-mode-strip"), true);
    assert.deepEqual(strip.children.slice(1).map((b) => b.dataset.mode), ["new", "add", "remove"]);
    for (const id of ["new", "add", "remove"]) {
        assert.equal(toolbar.modeButtons[id].classList.contains("plx-magic-mode"), true);
        assert.equal(toolbar.modeButtons[id].classList.contains(`is-${id}`), true);
    }
    button(toolbar, "magic").click();
    assert.equal(strip.hidden, true);
    assert.equal(toolbar.root.classList.contains("has-mode-strip"), false);
    toolbar.hide();
});

const words = (toolbar) => Object.fromEntries(Object.entries(toolbar.modeText)
    .map(([id, text]) => [id, text.textContent]));

check("with nothing to change, Add and Remove wait: named for no ROI, and not clickable", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    assert.deepEqual(words(toolbar), { new: "Add", add: "Extend", remove: "Subtract" });
    assert.equal(toolbar.modeButtons.new.getAttribute("aria-disabled"), "false");
    assert.equal(toolbar.modeButtons.add.getAttribute("aria-disabled"), "true");
    assert.equal(toolbar.modeButtons.remove.getAttribute("aria-disabled"), "true");
    toolbar.modeButtons.add.click();
    assert.equal(tools.magicMode, "new");
    toolbar.hide();
});

check("the strip is headed by the category a mark goes into, and a new owner starts with none", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    assert.equal(toolbar.modeHead.hidden, true);
    tools.magicBar.setHead({ words: "Tumor", color: "#ff0000" });
    assert.equal(toolbar.modeHead.hidden, false);
    assert.equal(toolbar.modeHeadText.textContent, "Tumor");
    assert.equal(toolbar.modeStrip.children[0], toolbar.modeHead);
    tools.magicBar.setHead({});
    assert.equal(toolbar.modeHead.hidden, true);
    tools.magicBar.setHead({ words: "Tumor" });
    toolbar.magicBars().show({ owner: {} });
    assert.equal(toolbar.modeHead.hidden, true);
    toolbar.hide();
});

check("a mode on the strip is magic select's mode; the ROI it changes is named in its tooltip", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    // A selected ROI named Vessel, in Tumor: the one Extend and Subtract change.
    const vessel = { id: "v", name: "Vessel", category_id: "t" };
    Object.assign(tools.store, { selected: vessel, selectionId: "v", feature: (id) => (id === "v" ? vessel : null),
                                 category: (id) => (id === "t" ? { id: "t", label: "Tumor", color: "#f00" } : null) });
    button(toolbar, "magic").click();
    tools.magicBar.setTarget("Vessel");
    assert.deepEqual(words(toolbar), { new: "Add", add: "Extend",
                                       remove: "Subtract" });
    assert.equal(toolbar.modeButtons.add.title, "Extend Vessel");
    assert.equal(toolbar.modeButtons.remove.title, "Subtract from Vessel");
    assert.equal(toolbar.modeButtons.add.getAttribute("aria-disabled"), "false");
    toolbar.modeButtons.add.click();
    assert.equal(tools.magicMode, "add");
    assert.equal(toolbar.modeButtons.add.getAttribute("aria-checked"), "true");
    assert.equal(toolbar.modeButtons.new.getAttribute("aria-checked"), "false");
    assert.equal(toolbar.root.dataset.mode, "add");
    toolbar.modeButtons.remove.click();
    assert.equal(tools.magicMode, "remove");
    tools.magicBar.setTarget("A very long region name indeed, too long");
    assert.equal(words(toolbar).add, "Extend", "a long name never widens the strip");
    assert.equal(toolbar.modeButtons.add.title, "Extend A very long region name indeed, too long");
    toolbar.hide();
});

check("an owner's modeHost holds the strip instead of the bar", () => {
    const { toolbar } = panel();
    const host = new FakeElement("div");
    toolbar.show();
    const handle = toolbar.magicBars().show({ owner: "notebook", modeHost: host });
    assert.equal(toolbar.modeStrip.parentNode, host);
    assert.equal(toolbar.modeStrip.classList.contains("is-under-bar"), false);
    assert.equal(toolbar.root.classList.contains("has-mode-strip"), false);
    assert.equal(toolbar.modeStrip.hidden, false);
    assert.equal(toolbar.mode, "new");
    assert.equal(toolbar.magicTool, "click", "the bar's own default tool");
    handle.hide();
    assert.equal(toolbar.modeStrip.hidden, true);
    toolbar.hide();
});

check("a handle speaks only for its owner", () => {
    const { toolbar } = panel();
    toolbar.show();
    const bars = toolbar.magicBars();
    const first = bars.show({ owner: "a" });
    const second = bars.show({ owner: "b", mode: "add", tool: "paint" });
    assert.equal(first.isShown(), false);
    assert.equal(second.isShown(), true);
    first.setMode("remove");
    first.setTool("box");
    first.setTarget("Nope");
    first.hide();
    assert.equal(toolbar.mode, "add");
    assert.equal(toolbar.magicTool, "paint");
    assert.equal(toolbar.target, null);
    assert.equal(toolbar.open, true);
    second.setTarget("Vessel");
    assert.equal(toolbar.target, "Vessel");
    second.hide();
    assert.equal(toolbar.open, false);
    toolbar.hide();
});

check("the wand clicked again folds them away, back to no tool on a fresh panel", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    button(toolbar, "magic").click();
    assert.equal(tools.tool, null);
    assert.equal(toolbar.root.classList.contains("is-magic"), false);
    assert.equal(toolbar.drawer.inert, true);
    assert.equal(toolbar.drawer.getAttribute("aria-hidden"), "true");
    assert.equal(button(toolbar, "magic").getAttribute("aria-expanded"), "false");
    toolbar.hide();
});

check("...and back to the tool that was in hand before it", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "rectangle").click();
    button(toolbar, "magic").click();
    button(toolbar, "magic").click();
    assert.equal(tools.tool, "rectangle");
    assert.equal(toolbar.open, false);
    toolbar.hide();
});

check("another tool picked while they are out folds them too", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    button(toolbar, "freehand").click();
    assert.equal(tools.tool, "freehand");
    assert.equal(toolbar.open, false);
    toolbar.hide();
});

check("the wand breathes while an outline is on its way", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    tools.setMagicBusy(true);
    assert.equal(button(toolbar, "magic").getAttribute("aria-busy"), "true");
    tools.setMagicBusy(false);
    assert.equal(button(toolbar, "magic").getAttribute("aria-busy"), "false");
    toolbar.hide();
});

check("disarming the tools folds the options", () => {
    const { tools, toolbar } = panel();
    toolbar.show();
    button(toolbar, "magic").click();
    tools.hideMagicBar();
    assert.equal(toolbar.open, false);
    toolbar.hide();
});

check("a button's name shows under the bar while the pointer is on it, with no system tooltip", () => {
    const { toolbar } = panel();
    toolbar.show();
    const fire = (element, name) => {
        for (const fn of element.listeners.get(name) || []) fn({ type: name, target: element });
    };
    assert.equal(toolbar.name.classList.contains("is-shown"), false);
    fire(button(toolbar, "polygon"), "pointerenter");
    assert.equal(toolbar.name.textContent, "Polygon");
    assert.equal(toolbar.name.classList.contains("is-shown"), true);
    fire(button(toolbar, "polygon"), "pointerleave");
    assert.equal(toolbar.name.classList.contains("is-shown"), false);
    fire(toolbar.magicToolButtons.paint, "focus");
    assert.equal(toolbar.name.textContent, "Paint over it");
    assert.equal(toolbar.name.classList.contains("is-shown"), true);
    toolbar.hide();
    assert.equal(toolbar.name.classList.contains("is-shown"), false);
    for (const each of [...Object.values(toolbar.buttons), ...Object.values(toolbar.magicToolButtons)]) {
        assert.equal(each.title, "", each.getAttribute("aria-label"));
    }
});

check("options opened before the bar is on screen are out from its first frame", () => {
    const { tools, toolbar } = panel();
    tools.setTool("magic");
    assert.equal(toolbar.open, true);
    toolbar.show();
    assert.equal(toolbar.root.classList.contains("is-magic"), true);
    assert.equal(toolbar.drawer.inert, false);
    toolbar.hide();
});

/** The QC panel's bar: the category in hand before the tools, Done after. */
function qcBar() {
    const picked = [];
    const asked = [];
    let closed = 0;
    const toolbar = new ctx.__Toolbar({
        id: "qc_draw_bar", buttonId: "qc_draw_tool", label: "Add QC regions",
        tools: [{ id: "pan", icon: "fas fa-hand", label: "Pan" }, ...ctx.__Toolbar.TOOLS],
        onTool: (tool) => picked.push(tool),
        onCategory: (anchor) => asked.push(anchor),
        onDone: () => { closed += 1; },
    });
    return { toolbar, picked, asked, closed: () => closed };
}

check("an owner with a category gets it before the tools, named and coloured, and Done after", () => {
    const { toolbar } = qcBar();
    toolbar.setCategory({ words: "Tissue fold", color: "#f97316" });
    toolbar.show();
    const kids = toolbar.root.children;
    assert.equal(kids[0], toolbar.category);
    assert.equal(kids[1], toolbar.tools);
    const close = kids.findIndex((n) => n.classList.contains("plx-draw-bar-done"));
    assert.equal(close, kids.indexOf(toolbar.drawer) + 1, "Done straight after the tools' drawer");
    assert.equal(toolbar.categoryWords.textContent, "Tissue fold");
    assert.equal(toolbar.category.style["--plx-draw-bar-color"], "#f97316");
    assert.deepEqual(Object.keys(toolbar.buttons), ["pan", "polygon", "freehand", "rectangle", "magic"]);
    assert.equal(toolbar.buttons.pan.id, "qc_draw_tool_pan");
    toolbar.setCategory({ words: "Debris", color: "#22c55e" });
    assert.equal(toolbar.categoryWords.textContent, "Debris");
    toolbar.hide();
});

check("the category asks its owner, Done finishes, and a tool is picked", () => {
    const { toolbar, picked, asked, closed } = qcBar();
    toolbar.show();
    toolbar.category.click();
    assert.deepEqual(asked, [toolbar.category]);
    toolbar.buttons.rectangle.click();
    assert.deepEqual(picked, ["rectangle"]);
    toolbar.doneButton.click();
    assert.equal(closed(), 1);
    toolbar.hide();
});

check("the ROI panel's bar has no category, and Done after the tools", () => {
    const { toolbar } = panel();
    toolbar.show();
    assert.equal(toolbar.category, undefined);
    assert.equal(toolbar.root.children.indexOf(toolbar.doneButton), toolbar.root.children.indexOf(toolbar.drawer) + 1);
    toolbar.hide();
});

check("Done is a word with a tick, and puts the pen down through its owner", () => {
    const { tools, toolbar, done } = panel();
    toolbar.show();
    const done_ = toolbar.doneButton;
    assert.equal(done_.classList.contains("plx-draw-bar-done"), true);
    assert.equal(done_.children[0].className, "fas fa-check");
    const word = () => done_.children[1].children.find((w) => w.classList.contains("is-shown")).textContent;
    assert.equal(word(), "Done");
    toolbar.buttons.freehand.click();
    assert.equal(tools.tool, "freehand");
    done_.click();
    assert.equal(done(), 1);
    assert.equal(tools.tool, "select");
    toolbar.hide();
});

check("Done says how its save went: busy while it goes, then Saved for a moment, then Done", () => {
    const { toolbar } = panel();
    toolbar.show();
    const done_ = toolbar.doneButton;
    const word = () => done_.children[1].children.find((w) => w.classList.contains("is-shown")).textContent;
    timers.length = 0;
    toolbar.doneState("saving");
    assert.equal(word(), "Done");
    assert.equal(done_.dataset.state, "saving");
    assert.equal(done_.getAttribute("aria-busy"), "true");
    assert.equal(timers.length, 0, "Saving stays until the save is in");
    toolbar.doneState("saved");
    assert.equal(word(), "Saved");
    assert.equal(done_.dataset.state, "saved");
    assert.equal(timers.length, 1, "one clock, to put Done back");
    timers[0]();
    assert.equal(word(), "Done");
    assert.equal(done_.getAttribute("aria-busy"), "false");
    toolbar.doneState("saved");
    toolbar.hide();
    assert.equal(word(), "Done", "hidden, the bar comes back saying Done");
});

check("its note shows under the bar with a tick, and goes by itself", () => {
    const { toolbar } = panel();
    toolbar.show();
    assert.equal(toolbar.note.getAttribute("role"), "status", "a live region from the start");
    assert.equal(toolbar.noting, false);
    timers.length = 0;
    toolbar.confirm("ROIs saved");
    assert.equal(toolbar.noting, true);
    assert.equal(toolbar.note.children[0].className, "fas fa-check");
    assert.equal(toolbar.note.children[1].textContent, "ROIs saved");
    assert.equal(timers.length, 1, "one clock, to take it away");
    timers[0]();
    assert.equal(toolbar.noting, false);
    toolbar.hide();
});

check("Saving… has no tick and stays; a warning has no tick; a tool's name takes the note's place", () => {
    const { toolbar } = panel();
    toolbar.show();
    timers.length = 0;
    toolbar.confirm("Saving\u2026", { busy: true });
    assert.equal(toolbar.note.children.length, 1);
    assert.equal(toolbar.note.classList.contains("is-busy"), true);
    assert.equal(timers.length, 0, "no clock: the next note replaces it");
    toolbar.confirm("Not saved yet", { warn: true });
    assert.equal(toolbar.note.children.length, 1);
    assert.equal(toolbar.note.classList.contains("is-warn"), true);
    assert.equal(toolbar.note.classList.contains("is-busy"), false);
    toolbar.showName("Polygon");
    assert.equal(toolbar.noting, false);
    toolbar.confirm("ROIs saved");
    toolbar.hide();
    assert.equal(toolbar.noting, false, "hidden with the bar");
});

if (failures.length) {
    console.log(`\n${failures.length} check(s) failed`);
    process.exit(1);
}
