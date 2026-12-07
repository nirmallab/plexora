/**
 * A dropdown opened from inside a dialog puts its list inside that dialog.
 *
 * `showModal()` makes everything outside the dialog inert. A list appended to
 * <body> is then inert too, even though the Popover API draws it on top: the
 * wheel and the pointer fall through it to the dialog behind, the page
 * scrolls, and the dropdown's close-on-outside-scroll shuts the list. That is
 * "I cannot scroll down in the X / Y coordinate dropdown" in a plugin's
 * requirements form, and every other <select> in a modal dialog.
 *
 * Inertness itself needs a real browser; what is pinned here is the rule
 * that avoids it -- the list's parent -- and that it is still a popover, so
 * it stays in the top layer above the dialog.
 *
 * Run directly:  node tests/js/plexora_select_dialog_probe.mjs
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SOURCE = join(REPO, "plexora/client/src/js/views/plexoraSelect.js");

function makeElement(tag) {
    const attributes = new Map();
    const classes = new Set();
    const element = {
        tagName: String(tag).toUpperCase(),
        children: [],
        parentNode: null,
        style: { setProperty() {} },
        dataset: {},
        isConnected: true,
        popoverShown: false,
        classList: {
            add: (...names) => names.forEach((n) => classes.add(n)),
            remove: (...names) => names.forEach((n) => classes.delete(n)),
            toggle: (name, on) => ((on ?? !classes.has(name)) ? classes.add(name) : classes.delete(name)),
            contains: (name) => classes.has(name),
            [Symbol.iterator]: () => classes[Symbol.iterator](),
        },
        get className() { return [...classes].join(" "); },
        set className(value) { classes.clear(); String(value).split(/\s+/).filter(Boolean).forEach((c) => classes.add(c)); },
        set innerHTML(_) {},
        setAttribute: (k, v) => attributes.set(k, String(v)),
        getAttribute: (k) => (attributes.has(k) ? attributes.get(k) : null),
        addEventListener() {},
        appendChild(child) { child.parentNode = element; element.children.push(child); return child; },
        after(node) { node.parentNode = element.parentNode; },
        closest(selector) {
            for (let at = element; at; at = at.parentNode) if (at.tagName === String(selector).toUpperCase()) return at;
            return null;
        },
        // The list's parts: the value span, the items box and the foot exist;
        // there is no search field (fewer than eight choices) and no selection.
        querySelector: (selector) => (selector === "input" || selector === ".is-selected" ? null : makeElement("div")),
        querySelectorAll: () => [],
        getBoundingClientRect: () => ({ left: 100, right: 300, top: 100, bottom: 130, width: 200, height: 30 }),
        offsetHeight: 120,
        offsetWidth: 200,
        focus() {},
        showPopover() { element.popoverShown = true; },
        matches: () => false,
        remove() {},
    };
    return element;
}

function makeSelect() {
    const select = makeElement("select");
    select.options = [{ textContent: "X column…", value: "", style: {} }, { textContent: "x_centroid", value: "x_centroid", style: {} }];
    select.selectedIndex = 0;
    select.disabled = false;
    select.hidden = false;
    select.multiple = false;
    select.size = 0;
    select.title = "";
    select.id = "";
    return select;
}

const body = makeElement("body");
class HTMLSelectElement {}
for (const key of ["value", "selectedIndex", "disabled"]) {
    Object.defineProperty(HTMLSelectElement.prototype, key, { configurable: true, get() { return this["_" + key]; }, set(v) { this["_" + key] = v; } });
}
const context = createContext({
    document: {
        readyState: "complete",
        body,
        documentElement: makeElement("html"),
        createElement: makeElement,
        querySelectorAll: () => [],
        addEventListener() {},
        removeEventListener() {},
    },
    HTMLSelectElement,
    MutationObserver: class { observe() {} },
    requestAnimationFrame: () => 0,
    getComputedStyle: () => ({ getPropertyValue: () => "" }),
    setTimeout,
    innerHeight: 800,
    innerWidth: 1200,
    addEventListener() {},
});
context.window = context;
runInContext(readFileSync(SOURCE, "utf8"), context, { filename: SOURCE });
const { PlexoraSelect } = context;

function openFrom(parent) {
    const select = makeSelect();
    parent.appendChild(select);
    const dropdown = PlexoraSelect.upgrade(select);
    // The button sits where the select does.
    dropdown.button.parentNode = parent;
    dropdown.open();
    const list = dropdown.list;
    dropdown.close(true);
    return { parent: list.parentNode.tagName, popover: list.getAttribute("popover"), shown: list.popoverShown };
}

const dialog = makeElement("dialog");
body.appendChild(dialog);
const section = makeElement("section");
dialog.appendChild(section);

console.log(JSON.stringify({
    in_dialog: openFrom(section),
    on_page: openFrom(body),
}));
