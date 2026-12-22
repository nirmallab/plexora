// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed,
// done through the app the way a user does it.
//
//   open <Folder>            home card -> Browse -> <Folder> -> <Folder>.ome.tif -> Open
//                            (creates project <folder lower-case>, image only)
//   attach <Folder>          /edit_config/<folder>: <Folder>_mask.ome.tif + <Folder>.csv, Save
//   warm <url> ...           open each viewer once: a project's first open after it is
//                            created can reload the page, and a take must not meet that.
//                            Quality Control is NOT opened: take 10 films its first open.
//
// Run from the work dir (where playwright is); stubs.mjs is beside this file.
import { chromium } from "playwright";
import stubs from "./stubs.mjs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8797}`;
const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraQC/Images";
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
  if (!(await name(F).count())) await page.locator(".plx-explorer-crumb").filter({ hasText: /^Images$/ }).last().click();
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
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
await b.close();
