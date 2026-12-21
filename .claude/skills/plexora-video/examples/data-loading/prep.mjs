// node prep.mjs <step> [args]  -- real work between takes, unfilmed. A take
// shows a click that opens another page only as a press (the recorder cannot
// film across a navigation), so the work that click would do is done here,
// the way a user does it, before the next take films its result.
//
//   open-image          home card -> Browse -> Sample_01 -> Sample_01.ome.tif -> Open
//                       (creates project sample_01, image only)
//   add-data            /edit_config/sample_01: mask + data paths, Save
//                       (the app returns to the viewer once it has read them)
//   warm <url> ...      open each viewer once: a project's first open after it
//                       is created can reload the page, and a take must not meet that
//
// Run from the work dir (where playwright is); stubs.mjs is beside this file.
import { chromium } from "playwright";
import stubs from "./stubs.mjs";

const APP = "http://127.0.0.1:8791";
const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraDemo";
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

if (step === "open-image") {
  await page.goto(APP + "/");
  await page.click("#quick_view_go");
  await name("Sample_01").dblclick();
  await name("Sample_01.ome.tif").click();
  await page.click(".plx-explorer-primary");
  await page.waitForURL(/\/sample_01$/, { timeout: 120000 });
  await ready();
} else if (step === "add-data") {
  await page.goto(APP + "/edit_config/sample_01");
  await page.fill("#edit_segmentation", `${DEMO}/Sample_01/Sample_01_mask.ome.tif`);
  await page.fill("#edit_data", `${DEMO}/Sample_01/Sample_01.csv`);
  await page.click("#edit_save");
  await page.waitForURL(/\/sample_01$/, { timeout: 600000 });
  await ready();
  if (!(await page.locator("#cell_mode_outlines").count())) throw new Error("add-data: the viewer has no cell modes after Save");
} else if (step === "warm") {
  for (const u of args) await ready(u);
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
await b.close();
