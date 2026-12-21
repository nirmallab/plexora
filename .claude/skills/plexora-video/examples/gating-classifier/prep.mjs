// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed,
// done through the app the way a user does it.
//
//   open <Folder>            home card -> Browse -> <Folder> -> <Folder>.ome.tif -> Open
//                            (creates project <folder lower-case>, image only)
//   attach <Folder>          /edit_config/<folder>: <Folder>_mask.ome.tif + <Folder>.csv, Save
//   warm <url> ...           open each viewer once: a project's first open after it is
//                            created can reload the page, and a take must not meet that
//   confirm <Folder>         open Thresholding once and answer its first-open setup with
//                            log normalisation on (what take 10 films, for Sample_01)
//   clf <step> ...           the Part 2 state a take starts from, when its earlier takes
//                            are not filmed in the same run: wand (classifier mode, CD68,
//                            the wand's run), label (the negatives 120 clicks), review
//                            (130's keys)
//
// Run from the work dir (where playwright is); stubs.mjs is beside this file.
import { chromium } from "playwright";
import stubs from "./stubs.mjs";
import fs from "fs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8792}`;
const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraGating";
const [step, ...args] = process.argv.slice(2);
const b = await chromium.launch({ channel: "chrome", headless: true });
const page = await (await b.newContext({ viewport: { width: 1920, height: 1080 } })).newPage();
await stubs(page);
const name = (n) => page.locator(".plx-explorer-name").filter({ hasText: new RegExp(`^${n.replace(/\./g, "\\.")}$`) }).first();

async function ready(url) {
  if (url) await page.goto(url);
  for (let i = 0; i < 60; i++) {
    try { if (await page.evaluate(() => !!window.__plexoraReady)) break; } catch (e) { /* reloading */ }
    await page.waitForTimeout(500);
  }
  await page.waitForTimeout(6000);
}

const F = args[0], id = (F || "").toLowerCase();
if (step === "open") {
  await page.goto(APP + "/");
  await page.click("#quick_view_go");
  // the explorer reopens the last folder it showed: climb to the demo folder first
  await page.waitForSelector(".plx-explorer-name");
  if (!(await name(F).count())) await page.locator(".plx-explorer-crumb").filter({ hasText: /^PlexoraGating$/ }).last().click();
  await name(F).dblclick();
  await name(`${F}.ome.tif`).click();
  await page.click(".plx-explorer-primary");
  await page.waitForURL(new RegExp(`/${id}$`), { timeout: 120000 });
  await ready();
} else if (step === "attach") {
  await page.goto(`${APP}/edit_config/${id}`);
  await page.fill("#edit_segmentation", `${DEMO}/${F}/${F}_mask.ome.tif`);
  await page.fill("#edit_data", `${DEMO}/${F}/${F}.csv`);
  await page.click("#edit_save");
  await page.waitForURL(new RegExp(`/${id}$`), { timeout: 600000 });
  await ready();
  if (!(await page.locator("#cell_mode_outlines").count())) throw new Error(`attach ${F}: no cell modes after Save`);
} else if (step === "warm") {
  for (const u of args) await ready(u);
} else if (step === "confirm") {
  await ready(`${APP}/${id}?tool=gating`);
  if (await page.locator("dialog.requirements-modal").count()) {
    await page.check("dialog.requirements-modal input[type=checkbox]");
    await page.click('dialog.requirements-modal [data-action="save"]');
    await page.waitForTimeout(4000);
  }
  if (!(await page.locator("#gate_marker_select").count())) throw new Error(`confirm ${F}: no gating panel`);
} else if (step === "clf") {
  const C = new Function(fs.readFileSync(new URL("./clf_cells.js", import.meta.url), "utf8") + "; return CLF;")();
  await ready(`${APP}/sample_01?tool=gating`);
  const st = () => page.evaluate(() => document.querySelector("#clf_summary")?.textContent || "");
  const at = (x, y) => page.evaluate(([x, y]) => {
    const v = window.__plexora.seaDragonViewer.viewer, p = v.world.getItemAt(0).imageToViewerElementCoordinates(new OpenSeadragon.Point(x, y));
    const r = v.element.getBoundingClientRect(); return [r.left + p.x, r.top + p.y];
  }, [x, y]);
  const fit = (f) => page.evaluate((f) => window.PlexoraViewerScene.fitRegion(window.__plexora.seaDragonViewer,
    { x: f[0] - f[2] / 2, y: f[1] - f[2] / 3, width: f[2], height: f[2] * 2 / 3 }, { immediately: true }), f);
  const run = async (sel) => { const before = await st(); await page.click(sel);
    for (let i = 0; i < 240 && ((await st()) === before || /…/.test(await page.evaluate(() => document.querySelector("#clf_status")?.textContent || ""))); i++) await page.waitForTimeout(500);
    await page.waitForTimeout(1000); };
  for (const s of args) {
    if (s === "wand") {
      if (!(await page.locator("#clf_run_button").isVisible())) {
        await page.click("#gating_mode_button"); await page.getByText("Single Cell Classifier", { exact: true }).first().click();
        await page.waitForTimeout(1000);
      }
      await page.evaluate(() => window.__plexora.plugins.get("gating").sidebarController.setGateMarker("CD68", { force: true }));
      await page.waitForTimeout(2000);
      await run("#clf_run_button");
    } else if (s === "label") {
      await fit(C.FIELD); await page.waitForTimeout(2500);
      await page.click("#clf_negative_button");
      for (const [x, y] of C.NEG) { const p = await at(x, y); await page.mouse.click(p[0], p[1]); await page.waitForTimeout(700); }
      await page.keyboard.press("Escape");
    } else if (s === "review") {
      await page.click("#clf_review_button"); await page.waitForTimeout(2500);
      for (const k of C.REVIEW) { await page.keyboard.press(k); await page.waitForTimeout(2000); }
      await page.keyboard.press("Escape");
    }
    console.log("clf", s, await st());
  }
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
await b.close();
