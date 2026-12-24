// A menu follows its button when the bar holding it is drawn again (scimapUi.js float, isOpen): a press on the new
// button closes the menu, and is not a press outside that closes it and opens it again.
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const listeners = [];
class El {
    constructor() { this.isConnected = true; this.style = {}; this.attrs = {}; this.classes = new Set(); this.scrollHeight = 100; }
    get classList() { const c = this.classes; return { add: (...n) => n.forEach((x) => c.add(x)), remove: (...n) => n.forEach((x) => c.delete(x)), toggle: (n, on) => (on ? c.add(n) : c.delete(n)), contains: (n) => c.has(n) }; }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener() {}
    append() {}
    remove() {}
    focus() {}
    contains(e) { return e === this; }
    getBoundingClientRect() { return { left: 0, right: 100, top: 0, bottom: 20, width: 100, height: 20 }; }
}
const document = { body: new El(), querySelector: () => null,
    addEventListener: (type, fn) => listeners.push([type, fn]),
    removeEventListener: (type, fn) => { const i = listeners.findIndex(([t, f]) => t === type && f === fn); if (i >= 0) listeners.splice(i, 1); } };
const window = { ScimapDom: { h: () => new El(), icon: () => new El() }, innerWidth: 1000, innerHeight: 800, dispatchEvent() {},
    addEventListener() {}, removeEventListener() {}, matchMedia: () => ({ matches: true }) };
vm.runInNewContext(fs.readFileSync(path.join(root, "plexora/plugins/scimap/static/scimapUi.js"), "utf8"),
    { window, document, setTimeout: (f) => f(), clearTimeout() {}, requestAnimationFrame: (f) => f(), Event: class {}, console });
const UI = window.ScimapUi;

function check(name, ok) { if (!ok) { console.error("FAIL", name); process.exit(1); } console.log("ok  " + name); }
const press = (target) => listeners.filter(([t]) => t === "pointerdown").forEach(([, f]) => f({ target }));

let button = new El();
const menu = new El();
const first = button;
UI.float(button, menu, { reanchor: () => button });
first.isConnected = false;                // the bar is drawn again
button = new El();
press(button);
check("a press on the redrawn button is not a press outside", UI.isOpen(button));
check("the redrawn button shows it is open", button.attrs["aria-expanded"] === "true" && button.classes.has("is-open"));
check("opening from it again closes the menu", UI.float(button, menu, {}) === null && !UI.isOpen());
UI.float(button, menu, {});
press(new El());
check("a press elsewhere closes it", !UI.isOpen());
