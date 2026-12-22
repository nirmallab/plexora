// The SCIMAP notebook's Cell types builder opened, closed with Done and opened again, with the notebook
// reached the way the app reaches it: through the router (services/appRouter.js), as a page fragment
// swapped into a live viewer document, a few milliseconds of latency on every fetch
// (tests/test_browser_scimap_sheet.py).
//
// The builder's body (one node, moved into each sheet) came back blank on the second open: closing a
// sheet goes Back one entry, the router took that popstate for a navigation and remounted the notebook
// while the sheet was still fading out, and the fade (fill: forwards) outlived the sheet on the
// detached body, where getAnimations() no longer finds it.
//
// Prints one line of JSON: {opens: [...], closes: [...], backCloses, afterBack, backForward, raced}.
import path from "node:path";
import { CHROME, REPO, playwright } from "./lib.mjs";

const ORIGIN = "http://px.test";
const LATENCY = +(process.env.SCIMAP_SHEET_LATENCY_MS || 40);
const STATIC = path.join(REPO, "plexora", "plugins", "scimap", "static");
const CLIENT = path.join(REPO, "plexora", "client");

const VIEWER = `<!doctype html><html><head><meta charset="utf-8"><title>proj</title>
<script>window.plexoraBaseUrl = () => ""; window.flaskVariables = { datasources: ["proj"] };</script>
<style>.plexora-view-hidden { visibility: hidden; } body { margin: 0; font: 13px system-ui; }</style>
</head><body data-plexora-datasource="proj"><div id="container" style="position:fixed;inset:0">viewer</div>
<div id="plexora_page_host" hidden></div>
<script src="/client/src/js/services/pageBoot.js"></script>
<script src="/client/src/js/services/appRouter.js"></script></body></html>`;

// The notebook page as the server renders its fragment: the workspace root and the plugin's scripts.
const NOTEBOOK = `<!doctype html><html><head><title>Notebook</title>
<link rel="stylesheet" href="/static/scimap.css"><link rel="stylesheet" href="/static/scimapBuilder.css"></head><body>
<div class="sm-workspace" id="sm_workspace" style="position:fixed;inset:0;--surface-0:#eef0f3;--surface-1:#fff">
  <div class="sm-header" style="height:56px;background:#fff">Notebook</div>
  <div class="sm-body"><div class="sm-host" style="width:900px;padding:16px"></div></div></div>
<script src="/client/node_modules/d3/dist/d3.min.js"></script>
<script src="/static/scimapIcons.js"></script><script src="/static/scimapApi.js"></script>
<script src="/static/scimapSheet.js"></script><script src="/static/scimapBuilder.js"></script>
<script src="/fake/workspace.js"></script>
</body></html>`;

const OTHER = `<!doctype html><html><head><title>Other</title></head><body><div id="other_page">another page</div></body></html>`;

// A stand-in for scimapWorkspace.js: one Cell types step, mounted by PlexoraPage on every swap, and on
// the way out the open sheet is closed as the real workspace closes it (destroy()).
const WORKSPACE = `PlexoraPage.register(() => {
  const root = document.getElementById("sm_workspace");
  if (!root || root.dataset.booted === "1") return null;
  root.dataset.booted = "1";
  window.__mounts = (window.__mounts || 0) + 1;
  const locals = new Map();
  const ws = { root, toast() {} };
  const ctx = { ws, nb: { id: "nb1", context: { projects: ["proj"] } }, setParams() {}, rerender() {}, run() {},
    local: (id) => { if (!locals.has(id)) locals.set(id, {}); return locals.get(id); } };
  window.__scimap = ws;
  const cell = { id: "c1", tool: "celltypes", gated: ["CD3", "CD4", "CD8"] };
  const values = { engine: "strict", route: "custom", tissue: "Tonsil", matches_ok: true,
    matches: { CD3: "CD3", CD4: "CD4", CD8: "CD8" }, rules: [{ parent: "all", name: "T cell", rule: "CD3+" }], states: [] };
  root.querySelector(".sm-host").replaceChildren(ScimapBuilder.step(cell, ctx, values));
  return () => {
    if (window.ScimapSheet && ScimapSheet.current) {
      try { ScimapSheet.current.close({ leaving: true, instant: true }); } catch (e) { /* already gone */ }
    }
  };
});`;

const TREE = { panel: ["CD3", "CD4", "CD8", "CD45", "CD20"], text: "Immune cell: CD45+\n    T cell: CD3+\n        CD4 T cell: CD4+\n        CD8 T cell: CD8+\n    B cell: CD20+\n",
    match: [{ ch: "CD3", st: "matched", to: "CD3" }, { ch: "CD4", st: "matched", to: "CD4" }, { ch: "CD8", st: "matched", to: "CD8" }],
    kbStates: [], reads: [], gates: {}, sample: {} };

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const { chromium } = await playwright();
let browser;
try {
    browser = await chromium.launch({ executablePath: CHROME, headless: true });
} catch (error) {
    browser = await chromium.launch({ headless: true });
}
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const fragments = { "/nb": 0, "/other": 0 };

await page.route(ORIGIN + "/**", async (route) => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    if (p.startsWith("/client/")) return route.fulfill({ path: path.join(CLIENT, p.slice(8)) });
    if (p.startsWith("/static/")) return route.fulfill({ path: path.join(STATIC, p.slice(8)) });
    if (p === "/fake/workspace.js") return route.fulfill({ body: WORKSPACE, contentType: "text/javascript" });
    if (p.includes("/celltypes/")) {
        await pause(LATENCY);
        const body = p.endsWith("/tree") ? TREE : { success: true, problems: [], types: [] };
        return route.fulfill({ body: JSON.stringify(body), contentType: "application/json" });
    }
    if (p === "/proj") return route.fulfill({ body: VIEWER, contentType: "text/html" });
    if (p in fragments) {
        fragments[p] += 1;
        await pause(LATENCY);
        return route.fulfill({ body: p === "/nb" ? NOTEBOOK : OTHER, contentType: "text/html" });
    }
    return route.fulfill({ status: 404, body: "" });
});

await page.goto(ORIGIN + "/proj");
await page.evaluate(() => window.PlexoraRouter.go("/nb"));
const STEP_NODE = ".sm-ctb-step .sg-wrap .node:not(.root)";
await page.waitForSelector(STEP_NODE, { timeout: 15000 });
await pause(400);

// What is on screen: the open sheet, the builder's body in it, and whether a cell type is really seen
// (drawn, in the canvas, the topmost thing at its centre).
const probe = () => page.evaluate(() => {
    const sheet = document.querySelector(".sm-sheet.sm-ctb-sheet");
    const main = sheet && sheet.querySelector(":scope > .main");
    const canvas = document.getElementById("ctb-canvas");
    const nodes = [...document.querySelectorAll(".sm-sheet #ctb-world .node:not(.leaving)")];
    const c = canvas && canvas.getBoundingClientRect();
    const seen = nodes.filter((n) => {
        const r = n.getBoundingClientRect();
        if (!c || !r.width || r.right < c.left || r.left > c.right || r.bottom < c.top || r.top > c.bottom) return false;
        const x = Math.min(Math.max(r.left + r.width / 2, c.left + 1), c.right - 1);
        const y = Math.min(Math.max(r.top + r.height / 2, c.top + 1), c.bottom - 1);
        const hit = document.elementFromPoint(x, y);
        let shown = 1;   // what an opacity on the node or any box around it leaves of it
        for (let e = n; e; e = e.parentElement) shown *= parseFloat(getComputedStyle(e).opacity);
        return !!hit && n.contains(hit) && shown > 0.5;
    }).length;
    return {
        sheets: document.querySelectorAll(".sm-sheet").length,
        scrims: document.querySelectorAll(".sm-sheet-scrim").length,
        mainInSheet: !!main,
        mainOpacity: main ? getComputedStyle(main).opacity : null,
        canvas: c ? [Math.round(c.width), Math.round(c.height)] : null,
        nodes: nodes.length,
        seen,
        mounts: window.__mounts || 0,
        url: location.pathname,
    };
});

const out = { latency: LATENCY, opens: [], closes: [] };
for (let i = 0; i < 3; i++) {
    await page.click(STEP_NODE);
    await pause(1300);
    out.opens.push(await probe());
    await page.click("#ctb-bClose");
    await pause(900);
    out.closes.push(Object.assign(await probe(), { fragments: fragments["/nb"] }));
}

// The browser's Back closes the open builder, and only that: the notebook stays as it is.
await page.click(STEP_NODE);
await pause(1300);
const mountsBefore = await page.evaluate(() => window.__mounts);
await page.goBack();
await pause(900);
out.backCloses = Object.assign(await probe(), { remounted: (await page.evaluate(() => window.__mounts)) - mountsBefore });
await page.click(STEP_NODE);
await pause(1300);
out.afterBack = await probe();
await page.click("#ctb-bClose");
await pause(900);

// Back and forward between two different pages still route.
await page.evaluate(() => window.PlexoraRouter.go("/other"));
await page.waitForSelector("#other_page", { timeout: 10000 });
const before = fragments["/nb"];
await page.goBack();
await page.waitForSelector(STEP_NODE, { timeout: 10000 });
const backed = { url: new URL(page.url()).pathname, fragments: fragments["/nb"] - before };
await page.goForward();
await page.waitForSelector("#other_page", { timeout: 10000 });
out.backForward = { back: backed, forwardUrl: new URL(page.url()).pathname, otherFetches: fragments["/other"] };
await page.goBack();
await page.waitForSelector(STEP_NODE, { timeout: 10000 });
await pause(400);

// The notebook drawn again while the builder is still closing (a remount that is not the router's
// popstate: the page's own redraw), then the builder opened again.
await page.click(STEP_NODE);
await pause(1300);
await page.click("#ctb-bClose");
await pause(20);
await page.evaluate(() => window.PlexoraRouter.go(location.href, { push: false }));
await pause(1200);
await page.waitForSelector(STEP_NODE, { timeout: 10000 });
await page.click(STEP_NODE);
await pause(1300);
out.raced = await probe();

out.errors = errors;
await browser.close();
console.log(JSON.stringify(out));
