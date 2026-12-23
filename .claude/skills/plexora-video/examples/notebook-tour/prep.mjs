// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed, done the
// way a user does it (the app's own screens and routes). Run from the work dir (where
// playwright is); ids.json there records what was made.
//
//   dataset <folder> <name>   New dataset from a folder (the New Dataset dialog's routes:
//                             scan, then create), e.g. /Users/Shared/PlexoraNotebook/CRC "CRC"
//   notebook                  Tools > Single-cell analysis's route for the dataset: makes its
//                             first notebook (not prepared), as the press in take 10 would
//   warm <url> ...            open each page once (a viewer's first open can reload)
//   build                     on the notebook, after take 35: Name groups (the suggestions,
//                             tidied: "(likely)" and "?" dropped, output column cell_type,
//                             Save names), then UMAP, Cell composition and Cell–cell
//                             interaction, each added from the tool list and Run
//   second <title>            a second notebook on the dataset (so the Notebook menu lists two)
//   view <step title>         the step menu's View in tissue, clicked for real (it records the
//                             overlay and opens the viewer), so take 45 films where it lands
//   subset-off                put the notebook back on All cells (a re-run of take 60 alone)
import { chromium } from "playwright";
import fs from "node:fs";
import stubs from "./stubs.mjs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8791}`;
const IDS = "ids.json";
const ids = fs.existsSync(IDS) ? JSON.parse(fs.readFileSync(IDS, "utf8")) : {};
const save = () => fs.writeFileSync(IDS, JSON.stringify(ids, null, 1));
const [step, ...args] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function api(path, body, method) {
  const r = await fetch(APP + path, body === undefined ? { method: method || "GET" }
    : { method: method || "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return r.json();
}

let browser, page;
async function open(url) {
  browser = await chromium.launch({ channel: "chrome", headless: true });
  page = await (await browser.newContext({ viewport: { width: 1920, height: 1080 } })).newPage();
  await stubs(page);
  page.on("pageerror", (e) => console.log("PAGEERR", e.message));
  await page.goto(url);
}
const NB = () => `${APP}/plugins/scimap/notebook/${ids.notebook}`;
async function notebookReady() {
  await page.waitForFunction(() => window.__scimap && document.querySelector(".sm-cell[data-cell]"), null, { timeout: 120000 });
  await sleep(2500);
}
// a step's state, by its title (the last step with that title)
const stateOf = (title) => page.evaluate((t) => {
  const c = [...document.querySelectorAll(".sm-cell[data-cell]")].filter((c) => c.querySelector(".sm-cell-title")?.textContent.trim() === t).pop();
  return c ? c.querySelector(".sm-cell-head").textContent : "";
}, title);
async function runLast(title) {
  const cell = page.locator(".sm-cell[data-cell]").last();
  await cell.locator(".sm-stepbar [data-run]").first().click();
  for (let i = 0; i < 600; i++) {
    await sleep(1000);
    const s = await stateOf(title);
    if (/Done/.test(s) && !/Running|Queued/.test(s)) return;
    if (/Failed/.test(s)) throw new Error(`${title} failed`);
  }
  throw new Error(`${title} did not finish`);
}

if (step === "dataset") {
  const [folder, name] = args;
  const s = await api("/datasets/scan", { paths: [folder] });
  let snap;
  for (let i = 0; i < 300; i++) { snap = await api(`/datasets/scan/${s.token}`); if (!snap.pending) break; await sleep(1000); }
  if (snap.counts.matched !== 3) throw new Error(`scan: ${JSON.stringify(snap.counts)}`);
  await api(`/datasets/scan/${s.token}/create`, { name });
  let st;
  for (let i = 0; i < 1200; i++) { st = await api(`/datasets/scan/${s.token}/create`); if (!["pending", "running"].includes(st.status)) break; await sleep(1000); }
  if (st.status !== "ready" || !st.dataset) throw new Error(`create: ${JSON.stringify(st).slice(0, 300)}`);
  ids.dataset = st.dataset.id; ids.projects = st.dataset.projects; save();
} else if (step === "notebook") {
  const r = await fetch(`${APP}/plugins/scimap/notebook?dataset=${ids.dataset}`, { redirect: "manual" });
  const m = (r.headers.get("location") || "").match(/notebook\/(nb_[0-9a-f]+)/);
  if (!m) throw new Error(`notebook: no redirect (${r.status})`);
  ids.notebook = m[1]; save();
} else if (step === "warm") {
  await open(args[0]);
  for (const u of args) {
    if (u !== args[0]) await page.goto(u);
    for (let i = 0; i < 60; i++) {
      try { if (await page.evaluate(() => !!(window.__plexoraReady || window.__scimap))) break; } catch (e) { /* reloading */ }
      await sleep(500);
    }
    await sleep(6000);
  }
} else if (step === "build") {
  await open(NB());
  await notebookReady();
  // Name groups: the suggestions, tidied the way a user would name them
  await page.click("button.sm-tool[data-tool=name_groups]");
  await page.waitForSelector("text=Accept suggestions", { timeout: 60000 });
  await sleep(1500);
  await page.click("text=Accept suggestions");
  await sleep(1000);
  const more = page.locator("text=/Show all \\d+ groups/");
  if (await more.count()) { await more.click(); await sleep(500); }
  const names = await page.evaluate(() => [...document.querySelectorAll("input[aria-label^='Name for ']")]
    .map((i) => [i.getAttribute("aria-label").slice(9), i.value]));
  for (const [k, v] of names) {
    let n = v.replace(/\s*\(likely\)\s*$/, "").replace(/\?$/, "").trim();
    if (!n) n = "Immune";
    const inp = page.locator(`input[aria-label='Name for ${k}']`);
    await inp.fill(n); await inp.press("Tab"); await sleep(200); await page.keyboard.press("Escape");
  }
  const oc = page.locator("input[aria-label='Output column']");
  await oc.fill("cell_type"); await oc.press("Tab"); await sleep(500);
  await page.click("button:has-text('Save names')");
  for (let i = 0; i < 120 && !/Done/.test(await stateOf("Name groups")); i++) await sleep(1000);
  for (const [tool, title] of [["umap", "UMAP"], ["composition", "Cell composition"], ["interaction", "Cell–cell interaction"]]) {
    await page.click(`button.sm-tool[data-tool=${tool}]`);
    await page.waitForFunction((t) => [...document.querySelectorAll(".sm-cell[data-cell] .sm-cell-title")].some((e) => e.textContent.trim() === t), title);
    await sleep(2000);
    await runLast(title);
    await sleep(1500);
  }
  console.log(await page.evaluate(() => [...document.querySelectorAll(".sm-cell[data-cell]")]
    .map((c) => c.querySelector(".sm-cell-title")?.textContent + ": " + (c.querySelector(".sm-state-btn")?.textContent || "?")).join(" | ")));
} else if (step === "second") {
  const r = await api("/plugins/scimap/api/notebooks", { kind: "dataset", ref: ids.dataset, title: args[0] || "Neighborhoods", data: "same" });
  if (!r.notebook_id) throw new Error(`second: ${JSON.stringify(r).slice(0, 300)}`);
  ids.second = r.notebook_id; save();
} else if (step === "view") {
  await open(NB());
  await notebookReady();
  const title = args[0];
  const head = page.locator(".sm-cell[data-cell]").filter({ has: page.locator(".sm-cell-title", { hasText: title }) }).first();
  await head.locator(".sm-cell-head button[aria-label='Step menu']").click();
  await page.locator("[role=menuitem], .sm-menu button, .sm-menu-item").filter({ hasText: /^View in tissue/ }).first().click();
  await page.waitForURL(/\/Sample_0\d/, { timeout: 60000 });
  for (let i = 0; i < 60 && !(await page.evaluate(() => !!window.__plexoraReady).catch(() => false)); i++) await sleep(500);
  await sleep(6000);
  ids.viewUrl = page.url(); save();
} else if (step === "subset-off") {
  await api(`/plugins/scimap/api/notebooks/${ids.notebook}/subsets/use`, { subset: null });
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
if (browser) await browser.close();
