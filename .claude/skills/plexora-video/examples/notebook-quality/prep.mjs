// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed, done through the
// app's own routes or screens, the way the press it stands for would do it. Run from the work dir
// (where playwright is); ids.json there records what was made.
//
//   tables <key> <dataset name|-> <path> ...  the start page's Create (dataset) notebook: POST
//                             /plugins/scimap/api/tables with the paths (one path: a project
//                             notebook; several: one dataset of them); ids[key] = the notebook,
//                             ids[key + "_ds"] = its dataset
//   visit <key> <step>        open that notebook's setup (answering the first-time chooser with
//                             Custom when it is up) and press Next until <step> shows, so each
//                             page on the way is confirmed, as a user leaving it would
//   newctx <key> <from key>   Open dataset from the start page at ?new=1 (what take 65's press
//                             does): /plugins/scimap/notebook?dataset=<from's dataset>&new=1
//   mode <key> <guided|custom>  answer that notebook's first-time chooser (the workflow route's
//                             choose_mode): after Prepare it opens when the setup closes, or not,
//                             by a race, so a take that does not film it has it answered first
//   image <key> <project> <image> <mask>   link a tissue image and its mask to one of the notebook's
//                             projects (the page's Link an image)
//   run <key> <tool>          run the notebook's step of that tool (prepare, quality) and wait
//   add <key> <tool>          add a step at the end; ids[key + "_" + tool] = its cell
//   drop <key> <tool>         remove every step of a tool
//   review <key> <json>       Check quality's review with exactly these decisions ({finding: {choice, ...}}),
//                             what the takes before left, so any take can be filmed again on its own
//   ops <key> <json>          raw notebook ops
//   warm <url> ...            open each page once (a first open can be slow)
import { chromium } from "playwright";
import fs from "node:fs";
import stubs from "./stubs.mjs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8791}`;
const IDS = "ids.json";
const ids = fs.existsSync(IDS) ? JSON.parse(fs.readFileSync(IDS, "utf8")) : {};
const save = () => fs.writeFileSync(IDS, JSON.stringify(ids, null, 1));
const [step, ...args] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function api(path, body) {
  const r = await fetch(APP + path, body === undefined ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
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
const NB = (key) => `${APP}/plugins/scimap/notebook/${ids[key]}`;
const cells = async (key) => (await api(`/plugins/scimap/api/notebooks/${ids[key]}`)).view.notebook.cells;
const cellOf = async (key, tool) => (await cells(key)).filter((c) => c.tool === tool).pop().id;
async function ops(key, list) {
  const r = await (await fetch(`${APP}/plugins/scimap/api/notebooks/${ids[key]}`, { method: "PATCH",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ops: list }) })).json();
  if (r.success === false) throw new Error(`ops: ${JSON.stringify(r).slice(0, 400)}`);
  return r;
}
const onStep = (id) => page.evaluate((s) => !!document.querySelector(`[data-guide="setup.step:${s}"][aria-current="step"]`), id);

if (step === "tables") {
  const [key, name, ...paths] = args;
  const body = paths.length > 1 ? { paths, dataset: name === "-" ? null : name } : { path: paths[0] };
  const r = await api("/plugins/scimap/api/tables", body);
  if (!r.notebook_id) throw new Error(`tables: ${JSON.stringify(r).slice(0, 400)}`);
  ids[key] = r.notebook_id; ids[key + "_ds"] = r.dataset_id || null; save();
} else if (step === "visit") {
  const [key, target] = args;
  await open(NB(key));
  await page.waitForFunction(() => window.__scimap, null, { timeout: 120000 });
  await sleep(2500);
  const custom = page.locator("button.sm-mode-card[data-mode=custom]");
  if (await custom.count()) { await custom.click(); await sleep(1500); }
  if (!(await page.locator("main.sm-setup").count())) {
    // the notebook opened on its steps: Prepare data's own button opens the setup
    await page.locator(".sm-cell[data-cell] button", { hasText: /^Prepare data$/ }).first().click();
    await page.waitForSelector("main.sm-setup", { timeout: 30000 });
    await sleep(1500);
  }
  for (let i = 0; i < 8 && !(await onStep(target)); i++) {
    await page.locator("main.sm-setup button.sm-setup-go", { hasText: /^Next/ }).first().click();
    await sleep(2500);
  }
  if (!(await onStep(target))) throw new Error(`visit: never reached ${target}`);
  await sleep(1500);
} else if (step === "newctx") {
  const [key, from] = args;
  const ds = ids[from + "_ds"];
  if (!ds) throw new Error(`newctx: no dataset for ${from}`);
  const r = await fetch(`${APP}/plugins/scimap/notebook?dataset=${encodeURIComponent(ds)}&new=1`, { redirect: "manual" });
  const m = (r.headers.get("location") || "").match(/notebook\/(nb_[0-9a-f]+)/);
  if (!m) throw new Error(`newctx: no redirect (${r.status})`);
  ids[key] = m[1]; save();
} else if (step === "mode") {
  const [key, mode] = args;
  const r = await api(`/plugins/scimap/api/notebooks/${ids[key]}/workflow`, { ops: [{ op: "choose_mode", mode }] });
  if (r.success === false) throw new Error(`mode: ${JSON.stringify(r).slice(0, 300)}`);
} else if (step === "image") {
  const [key, project, image, mask] = args;
  const r = await api(`/plugins/scimap/api/notebooks/${ids[key]}/data/image`, { project, image, mask });
  if (r.success === false) throw new Error(`image: ${JSON.stringify(r).slice(0, 400)}`);
} else if (step === "ops") {
  await ops(args[0], JSON.parse(args[1]));
} else if (step === "add") {
  const [key, tool] = args;
  await ops(key, [{ op: "add_cell", tool }]);
  ids[`${key}_${tool}`] = await cellOf(key, tool); save();
} else if (step === "drop") {
  const [key, tool] = args;
  for (const c of await cells(key)) if (c.tool === tool) await ops(key, [{ op: "remove_cell", id: c.id }]);
} else if (step === "review") {
  // the review as the takes before left it: exactly these decisions
  const [key, json] = args;
  const id = await cellOf(key, "quality");
  const r = await api(`/plugins/scimap/api/notebooks/${ids[key]}/cells/${id}/review`);
  await ops(key, [{ op: "set_collapsed", id, collapsed: false },
    { op: "set_review", id, run_id: r.review.run_id, decisions: JSON.parse(json), seen: {} }]);
} else if (step === "run") {
  const [key, tool] = args;
  const id = await cellOf(key, tool);
  const t0 = Date.now();
  const r = await api(`/plugins/scimap/api/notebooks/${ids[key]}/cells/${id}/run`, { confirm: true });
  if (r.success === false) throw new Error(`run: ${JSON.stringify(r).slice(0, 400)}`);
  let c;
  do { await sleep(700); c = (await cells(key)).find((x) => x.id === id); } while (["running", "queued"].includes(c.state) || ["running", "queued"].includes((c.run || {}).status));
  if ((c.run || {}).status === "failed" || c.state === "failed") throw new Error(`run ${tool}: ${JSON.stringify(c.run).slice(0, 500)}`);
  console.log(tool, c.state, ((Date.now() - t0) / 1000).toFixed(0) + " s");
} else if (step === "warm") {
  await open(args[0]);
  for (const u of args) {
    if (u !== args[0]) await page.goto(u);
    for (let i = 0; i < 60; i++) {
      try { if (await page.evaluate(() => !!(window.__plexoraReady || window.__scimap))) break; } catch (e) { /* reloading */ }
      await sleep(500);
    }
    await sleep(5000);
  }
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
if (browser) await browser.close();
