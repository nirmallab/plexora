/**
 * The launch update check (views/updateDialog.js): once per launch, a found
 * update opens the Software Update dialog on its "available" state, and
 * nothing about the check can get in the way of starting Plexora.
 *
 * Each case loads the file into a fresh context with a small stand-in DOM,
 * a stubbed /update/check and a stubbed desktop shell, then runs the
 * exported autoCheck() as the page's timer would.
 *
 * Run directly:  node tests/js/update_launch_probe.mjs
 */

import { readFileSync } from "node:fs";
import { createContext, runInContext } from "node:vm";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

const REPO = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const SOURCE = readFileSync(join(REPO, "plexora/client/src/js/views/updateDialog.js"), "utf8");

const failures = [];
function check(name, condition, detail = "") {
    console.log(`${condition ? "ok" : "FAIL"} - ${name}${detail ? `  ${detail}` : ""}`);
    if (!condition) failures.push(name);
}

class FakeNode {
    constructor(tag) {
        this.tagName = String(tag).toUpperCase();
        this.childNodes = [];
        this.attributes = {};
        this.className = "";
        this.hidden = false;
        this.open = false;
        this.listeners = {};
        this.style = {};
        this.classList = { add() {}, remove() {}, toggle() {} };
        this._text = "";
    }
    set textContent(value) { this._text = String(value); this.childNodes = []; }
    get textContent() { return this._text + this.childNodes.map((c) => c.textContent).join(" "); }
    appendChild(child) { this.childNodes.push(child); child.parentNode = this; return child; }
    replaceChildren(...children) { this.childNodes = []; children.forEach((c) => this.appendChild(c)); }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    querySelector() { return null; }
    focus() {}
    remove() { this.removed = true; }
    showModal() { this.open = true; showModalCalls.push(this); }
    close() { this.open = false; (this.listeners.close || []).forEach((fn) => fn()); }
}

let showModalCalls = [];

function storage() {
    const data = new Map();
    return {
        getItem: (k) => (data.has(k) ? data.get(k) : null),
        setItem: (k, v) => data.set(k, String(v)),
        removeItem: (k) => data.delete(k),
    };
}

/**
 * One page load. `server` is /update/check's JSON or an Error to throw;
 * `shell` is checkUpdate's answer, an Error to reject with, or undefined for
 * no desktop shell. `session` carries sessionStorage across page loads of one
 * launch.
 */
function load({ server, shell, session = storage(), iframe = false, otherDialog = false,
                website = false, clock = { now: 1000, step: 0 } } = {}) {
    showModalCalls = [];
    const calls = { fetch: 0, shell: 0 };
    const badges = { nav_help_badge: new FakeNode("span"), nav_update_badge: new FakeNode("span") };
    badges.nav_help_badge.hidden = true;
    badges.nav_update_badge.hidden = true;
    const body = new FakeNode("body");
    const document = {
        readyState: "complete",
        body,
        createElement: (tag) => new FakeNode(tag),
        createTextNode: (text) => { const n = new FakeNode("#text"); n.textContent = text; return n; },
        getElementById: (id) => badges[id] || null,
        addEventListener() {},
        querySelector: (sel) => (sel === "dialog[open]" && otherDialog ? new FakeNode("dialog") : null),
    };
    const RealDate = Date;
    const FakeDate = class extends RealDate {
        static now() { const t = clock.now; clock.now += clock.step; return t; }
    };
    const context = {
        document,
        console,
        JSON,
        String,
        Number,
        Boolean,
        Math,
        Date: FakeDate,
        sessionStorage: session,
        localStorage: storage(),
        setTimeout: () => 0,
        clearTimeout: () => {},
        plexoraUrl: (path) => `/${path}`,
        fetch: async () => {
            calls.fetch += 1;
            if (server instanceof Error) throw server;
            return { ok: true, status: 200, json: async () => server };
        },
    };
    context.window = context;
    context.self = context;
    context.top = iframe ? {} : context;
    if (website) context.PlexoraBackend = { kind: "browser" };
    if (shell !== undefined) {
        context.PlexoraDesktop = {
            platform: "darwin",
            checkUpdate: async () => {
                calls.shell += 1;
                if (shell instanceof Error) throw shell;
                return shell;
            },
            openUrl: async () => {},
            onUpdateProgress: () => () => {},
            installUpdate: async () => {},
        };
    }
    createContext(context);
    runInContext(SOURCE, context, { filename: "updateDialog.js" });
    return {
        updates: context.PlexoraUpdates,
        calls,
        session,
        badge: () => !badges.nav_help_badge.hidden,
        dialogs: () => showModalCalls,
        dialogText: () => showModalCalls.map((d) => d.textContent).join(" | "),
    };
}

const DESKTOP_PREFS = { mode: "desktop", auto_check: true, skipped_version: null };
const FOUND = { current: "0.0.72", latest: "0.0.73", available: true, notes: "- Faster tiles",
                kind: "inplace", url: "https://example.invalid/v0.0.73" };
const NONE = { current: "0.0.72", latest: "0.0.72", available: false, notes: "", kind: "inplace" };

// -- desktop: found -> the dialog opens, once per launch ----------------------------
{
    const session = storage();
    const page = load({ server: DESKTOP_PREFS, shell: FOUND, session });
    await page.updates.autoCheck();
    check("desktop: a found update opens the Software Update dialog at launch",
          page.dialogs().length === 1 && page.dialogText().includes("Plexora 0.0.73 is available")
          && page.dialogText().includes("Update and Relaunch"), page.dialogText().slice(0, 200));
    check("...and puts the dot on Help", page.badge());

    const again = load({ server: DESKTOP_PREFS, shell: FOUND, session });
    await again.updates.autoCheck();
    check("a second page load of the same launch neither asks again nor opens it again",
          again.calls.fetch === 0 && again.calls.shell === 0 && again.dialogs().length === 0);

    const next = load({ server: DESKTOP_PREFS, shell: FOUND });
    await next.updates.autoCheck();
    check("the next launch asks again (no once-a-day wait) and opens it again",
          next.calls.shell === 1 && next.dialogs().length === 1);
}

// -- desktop: up to date -------------------------------------------------------------
{
    const page = load({ server: DESKTOP_PREFS, shell: NONE });
    await page.updates.autoCheck();
    check("desktop: up to date opens nothing and sets no dot", page.dialogs().length === 0 && !page.badge());
}

// -- offline never blocks, and is retried within the launch -----------------------
{
    const session = storage();
    const page = load({ server: DESKTOP_PREFS, shell: new Error("offline"), session });
    let threw = false;
    try { await page.updates.autoCheck(); } catch (error) { threw = true; }
    check("desktop offline: no error escapes, no dialog, no dot",
          !threw && page.dialogs().length === 0 && !page.badge());
    const later = load({ server: DESKTOP_PREFS, shell: FOUND, session });
    await later.updates.autoCheck();
    check("...and the launch's next page load tries again, and opens it when online",
          later.calls.shell === 1 && later.dialogs().length === 1);
}
{
    const page = load({ server: new TypeError("Failed to fetch"), shell: FOUND });
    let threw = false;
    try { await page.updates.autoCheck(); } catch (error) { threw = true; }
    check("no server answer: nothing escapes, the shell is not asked, no dialog",
          !threw && page.calls.shell === 0 && page.dialogs().length === 0);
}
{
    const page = load({ server: { mode: "pip", error: "Could not reach the package index (URLError)." } });
    await page.updates.autoCheck();
    check("pip server offline (its 200 with an error): no dialog, no dot",
          page.dialogs().length === 0 && !page.badge());
}

// -- the user's choices -----------------------------------------------------------
{
    const page = load({ server: { ...DESKTOP_PREFS, skipped_version: "0.0.73" }, shell: FOUND });
    await page.updates.autoCheck();
    check("a skipped version opens nothing and sets no dot", page.dialogs().length === 0 && !page.badge());
}
{
    const page = load({ server: { ...DESKTOP_PREFS, auto_check: false, disabled: true }, shell: FOUND });
    await page.updates.autoCheck();
    check("automatic checks turned off: the shell is not even asked",
          page.calls.shell === 0 && page.dialogs().length === 0);
}
{
    const page = load({ server: DESKTOP_PREFS, shell: { ...FOUND, kind: "unsupported" } });
    await page.updates.autoCheck();
    check("a build that cannot update itself opens nothing at launch", page.dialogs().length === 0);
}

// -- never in the way --------------------------------------------------------------
{
    const page = load({ server: DESKTOP_PREFS, shell: FOUND, clock: { now: 0, step: 30000 } });
    await page.updates.autoCheck();
    check("an answer slower than the prompt window only sets the dot",
          page.dialogs().length === 0 && page.badge());
}
{
    const page = load({ server: DESKTOP_PREFS, shell: FOUND, otherDialog: true });
    await page.updates.autoCheck();
    check("another dialog already open: no second dialog over it, the dot instead",
          page.dialogs().length === 0 && page.badge());
}
{
    const page = load({ server: { mode: "notebook", available: true, latest: "0.0.73",
                                  current: "0.0.72", can_install: true }, iframe: true });
    await page.updates.autoCheck();
    check("inside an iframe (a notebook's viewer): the dot only", page.dialogs().length === 0 && page.badge());
}
{
    const page = load({ server: DESKTOP_PREFS, website: true });
    await page.updates.autoCheck();
    check("the website asks nothing", page.calls.fetch === 0 && page.dialogs().length === 0);
}
{
    const page = load({ server: DESKTOP_PREFS });
    await page.updates.autoCheck();
    check("a browser tab of the desktop app leaves the prompt to the app's window",
          page.dialogs().length === 0);
}

// -- pip server ----------------------------------------------------------------------
{
    const page = load({ server: { mode: "pip", available: true, skipped: false, current: "0.0.72",
                                  latest: "0.0.73", can_install: true, can_restart: true,
                                  auto_check: true } });
    await page.updates.autoCheck();
    check("pip server: a found update opens the dialog with its install button",
          page.dialogs().length === 1 && page.dialogText().includes("Update and Restart"),
          page.dialogText().slice(0, 200));
}
{
    const page = load({ server: { mode: "pip", available: true, skipped: false, current: "0.0.72",
                                  latest: "0.0.73", can_install: false, kind: "conda",
                                  command: "pip install -U plexora", auto_check: true } });
    await page.updates.autoCheck();
    check("pip server that cannot install in place: the dialog shows the command",
          page.dialogs().length === 1 && page.dialogText().includes("pip install -U plexora"));
}

console.log(`\n${failures.length ? `FAILURES: ${failures.join(", ")}` : "all checks passed"}`);
process.exit(failures.length ? 1 : 0);
