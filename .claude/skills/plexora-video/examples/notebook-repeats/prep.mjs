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
//   samples <key> <csv>       the patient sheet in Sample details
//   ops <key> <json>          raw notebook ops
//   apply <key>               apply Check quality's review
//   channels <project> <csv>  name the image's channels as the cell table names its markers
//   lognorm <project>         Thresholding's first-time dialog, log normalisation on
//   gates <project> <json> [markers]   set those gates (log1p units), all or the named ones
//   regate <key> <marker> <json>  type that marker's gate for some images on Gate on the data, not applied
//   gate <key> auto|apply|both   Gate on the data: Auto gate what is not set, and Apply gates
//   celltypes <key> run|custom|graph|combine [tissue disease]  Cell types from gates: its choices on screen, and the run;
//                             graph takes the ready-made graph as it stands (Custom, no change), custom adds take 52's subtype (Customize, Epithelial, Add subtype) before it
//   rois <key> <json>        outlines (rois/make.py) saved through the notebook's ROI save; the ROIs step runs
//   fold <key> <tool>         every step folded but the last of that tool
//   unfold <key> <tool>       every step of that tool open
//   tissue <key>              press the cell types result's View in tissue (the viewer then shows it)
//   params <key> <tool> <json>  set a step's settings
//   colors <key> <column> <json>  the groups' colours in the notebook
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
    await page.waitForSelector("main.sm-setup", { timeout: 30000 * (+process.env.PV_WAIT_SCALE || 1) });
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
} else if (step === "samples") {
  // Sample details: the patient sheet read and saved, as Import CSV or Excel does
  const [key, file] = args, form = new FormData();
  form.append("file", new Blob([fs.readFileSync(file)]), file.split("/").pop());
  const r = await (await fetch(`${APP}/plugins/scimap/api/notebooks/${ids[key]}/samples/import`, { method: "POST", body: form })).json();
  if (!r.samples) throw new Error(`samples: ${JSON.stringify(r).slice(0, 300)}`);
  const w = await (await fetch(`${APP}/plugins/scimap/api/notebooks/${ids[key]}/samples`, { method: "PUT",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify({ samples: r.samples }) })).json();
  if (w.success === false) throw new Error(`samples: ${JSON.stringify(w).slice(0, 300)}`);
  console.log(JSON.stringify(w.samples || {}).slice(0, 300));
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
  if ((c.run || {}).status === "failed" || c.state === "failed") throw new Error(`run ${tool}: ${JSON.stringify(c.run.error || c.run).slice(0, 900)}`);
  console.log(tool, c.state, ((Date.now() - t0) / 1000).toFixed(0) + " s");
} else if (step === "apply") {
  // Check quality's review, applied from its summary, as the press does
  await open(NB(args[0]));
  await page.waitForSelector(".sm-qr-card-go", { timeout: 120000 });
  await sleep(2000);
  const cell = await cellOf(args[0], "quality");
  await page.evaluate(([nb, c]) => sessionStorage.setItem("scimap.qcreview.last." + nb,
    JSON.stringify({ [c]: { route: "summary", images: {}, folds: {} } })), [ids[args[0]], cell]);
  await page.locator(".sm-qr-card-go").first().click();
  await page.locator(".sm-qr-main button", { hasText: /^Apply decisions$/ }).first().click({ timeout: 30000 * (+process.env.PV_WAIT_SCALE || 1) });
  await page.waitForFunction(() => !document.querySelector(".sm-qr-main") && /cells of/.test(document.body.textContent), null, { timeout: 120000 });
  await sleep(2000);
} else if (step === "channels") {
  // the linked image's channels take the cell table's column names (its OME names carry cycle and dye)
  const [project, csv] = args;
  const cols = fs.readFileSync(csv, "utf8").split("\n", 1)[0].split(",");
  const names = cols.slice(1, cols.indexOf("X_centroid"));
  const r = await api("/rename_channels", { datasource: project, names });
  if (r.success === false) throw new Error(`channels: ${JSON.stringify(r).slice(0, 300)}`);
} else if (step === "lognorm" || step === "gates") {
  // lognorm: Thresholding's first-time dialog; gates: saved as a release on the slider saves them
  await open(`${APP}/${args[0]}?tool=gating`);
  if (step === "lognorm") {
    const go = page.locator('dialog.requirements-modal [data-action="save"]');
    await go.waitFor({ timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) });
    await page.locator("dialog.requirements-modal .requirement-inline-check input").first().click();
    await sleep(400); await go.click();
  }
  await page.waitForFunction(() => window.__plexora?.plugins?.get?.("gating")?.sidebarController?.gateMarker, null, { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) });
  await sleep(2500);
  if (step === "gates") {
    let all = JSON.parse(fs.readFileSync(args[1], "utf8")); all = all[args[0]] || all;   // one file for every image, or one image's
    for (const m of args[2] ? args[2].split(",") : Object.keys(all)) {
      await page.evaluate(async ([name, v]) => {
        const c = window.__plexora.plugins.get("gating").sidebarController;
        const EV = (typeof CSVGatingList !== "undefined" ? CSVGatingList : window.CSVGatingList).events;
        c.setGateMarker(name, { force: true });
        await new Promise((r) => setTimeout(r, 350));
        c.setGateRange([v, c.getGateRange(name)[1]], EV.SELECTION_CHANGED);
        await new Promise((r) => setTimeout(r, 450));
      }, [m, all[m]]);
    }
    await sleep(600);                   // the last save's debounce, then every save answered
    await page.evaluate(() => window.__plexora.plugins.get("gating").sidebarController.savesAnswered());
  }
  await sleep(2000);
} else if (step === "regate") {
  // one marker's gate in some images, typed on the Gate on the data step, not applied yet
  const [key, marker, json] = args;
  await open(NB(key));
  const c = `.sm-cell[data-cell="${await cellOf(key, "gate")}"]`;
  await page.waitForSelector(`${c} .sm-gate-mk`, { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) });
  await page.evaluate((s) => document.querySelector(s).scrollIntoView({ block: "start" }), c);
  await sleep(3000);
  await page.locator(`${c} .sm-gate-mk`, { hasText: new RegExp(`^${marker}$`) }).first().click(); await sleep(1200);
  for (const [image, v] of Object.entries(JSON.parse(json))) {
    await page.locator(`${c} input[placeholder^="Search"][placeholder$="images"]`).fill(image); await sleep(900);
    const box = page.locator(`${c} input[aria-label*="${image}"]:not([type=checkbox])`).first();
    await box.fill(String(v)); await box.press("Enter"); await sleep(900);
  }
  await sleep(1500);
} else if (step === "gate") {
  // the Gate on the data step: "auto" fills the markers with no gate; "apply" presses Apply gates; "both"
  const [key, how] = args;
  await open(NB(key));
  const c = `.sm-cell[data-cell="${await cellOf(key, "gate")}"]`;
  await page.waitForSelector(`${c} .sm-gate-autobtn`, { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) });
  await page.evaluate((s) => document.querySelector(s).scrollIntoView({ block: "start" }), c);
  await sleep(3000);
  if (how !== "apply") {
    await page.locator(`${c} .sm-gate-autobtn`).click();
    await page.waitForFunction((s) => /\bkept\b|gated in/.test(document.querySelector(`${s} .sm-gate-say`)?.textContent || ""), c, { timeout: 180000 });
    await sleep(1500);
  }
  if (how !== "auto") {
    const before = ((await cells(key)).find((x) => x.tool === "gate").run || {}).version || 0;
    await page.locator(`${c} button`, { hasText: /^Apply gates$/ }).last().click({ timeout: 180000 });
    let g;
    for (let i = 0; i < 200; i++) { await sleep(700); g = (await cells(key)).find((x) => x.tool === "gate"); if (g.state === "done" && (g.run || {}).version > before) break; }
    if (g.state !== "done" || !((g.run || {}).version > before)) throw new Error("gate: " + g.state);
  }
  await sleep(2500);
} else if (step === "celltypes") {
  // Cell types from gates on its own screens: the tissue, the disease, the matches, Automatic; run it when "run" is
  // given. "combine": the result's Combine with their types (runs again)
  const [key, how, tissue, disease] = args;
  await open(NB(key));
  const id = await cellOf(key, "celltypes"), c = `.sm-cell[data-cell="${id}"]`;
  await page.waitForSelector(c, { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) });
  await page.evaluate((s) => document.querySelector(s).scrollIntoView({ block: "start" }), c);
  await sleep(4000);
  if (how === "combine") await page.getByText("Combine with their types").first().click();
  else {
    const pick = async (b, name) => { await page.locator(b).click(); await sleep(700); await page.locator(`.opt[data-v="${name}"]`).locator("visible=true").last().click(); await sleep(1800); };
    await pick("#ctb-pT", tissue); await pick("#ctb-pD", disease);
    // every marker matched: there is nothing to press
    if (await page.locator("#ctb-mpOk").locator("visible=true").count()) { await page.locator("#ctb-mpOk").click(); await sleep(1500); }
    await page.locator("#ctb-rAuto").click(); await sleep(2500);
    if (how === "custom" || how === "graph") {
      await page.locator("#ctb-rCust").click(); await sleep(2500);
      if (how === "graph") await page.getByText("Customize this graph").first().click({ timeout: 4000 }).catch(() => {});
      if (how === "custom") {
      const at = await page.evaluate(() => { const e = [...document.querySelectorAll("#ctb-world .node")].find((n) => n.offsetParent && n.textContent.trim().startsWith("Epithelial")), r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; });
      await page.mouse.click(...at); await sleep(1500);
      await page.locator("#ctb-composer button", { hasText: "Add subtype" }).click(); await sleep(700);
      await page.locator("#ctb-cIn").fill("Proliferating tumor: Ki67+"); await page.locator("#ctb-cIn").press("Enter"); await sleep(1500);
      }
      await sleep(1500);
      await page.locator("#ctb-bClose").click(); await sleep(2500);
    }
    if (how === "run" || how === "custom" || how === "graph") await page.locator("button", { hasText: /^Run phenotyping$/ }).first().click();
  }
  if (how) {
    await sleep(4000); let g; const t0 = Date.now();
    for (let i = 0; i < 400; i++) { await sleep(700); g = (await cells(key)).find((x) => x.id === id); if (!["running", "queued"].includes((g.run || {}).status) && g.state === "done") break; }
    if (g.state !== "done") throw new Error("celltypes: " + g.state);
    console.log("celltypes", ((Date.now() - t0) / 1000 + 4).toFixed(0) + " s");
  }
  await sleep(2500);
} else if (step === "tissue") {
  await open(NB(args[0]));
  await page.waitForSelector(".sm-view-tissue", { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) }); await sleep(2500);
  await page.locator(`.sm-cell[data-cell="${await cellOf(args[0], "celltypes")}"] .sm-view-tissue`).first().click();
  await page.waitForURL(/tool=cell_explorer/, { timeout: 60000 * (+process.env.PV_WAIT_SCALE || 1) }); await sleep(4000);
} else if (step === "rois") {
  // rois <key> <json>: outlines saved through the notebook's own ROI save, which adds the ROIs step and runs it
  const r = await api(`/plugins/scimap/api/notebooks/${ids[args[0]]}/regions/save`, JSON.parse(fs.readFileSync(args[1], "utf8")));
  if (r.success === false || (r.ran || {}).error) throw new Error(`rois: ${JSON.stringify(r).slice(0, 400)}`);
  let c;
  do { await sleep(700); c = (await cells(args[0])).find((x) => x.tool === "regions"); } while (["running", "queued"].includes(c.state) || ["running", "queued"].includes((c.run || {}).status));
  if (c.state !== "done") throw new Error(`rois: ${JSON.stringify(c.run).slice(0, 400)}`);
} else if (step === "fold") {
  const all = await cells(args[0]), open = all.filter((c) => c.tool === args[1]).pop();
  await ops(args[0], all.map((c) => ({ op: "set_collapsed", id: c.id, collapsed: c !== open })));
} else if (step === "unfold") {
  // unfold <key> <tool>: every step of a tool open
  await ops(args[0], (await cells(args[0])).filter((c) => c.tool === args[1]).map((c) => ({ op: "set_collapsed", id: c.id, collapsed: false })));
} else if (step === "params") {
  const [key, tool, json] = args;
  await ops(key, [{ op: "set_params", id: await cellOf(key, tool), params: JSON.parse(json) }]);
} else if (step === "colors") {
  // the cell types' colours, everywhere in this notebook: {type: colour}
  const [key, column, file] = args;
  for (const [category, color] of Object.entries(JSON.parse(fs.readFileSync(file, "utf8")))) {
    const r = await api(`/plugins/scimap/api/notebooks/${ids[key]}/colors`, { column, category, color });
    if (r.success === false) throw new Error(`colors: ${JSON.stringify(r).slice(0, 200)}`);
  }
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
