// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed,
// done through the app the way a user does it.
//
//   open <Folder>     home card -> Browse -> <Folder> -> <Folder>.ome.tif -> Open
//                     (creates project <folder lower-case>: the image alone, no mask)
//   warm <url> ...    open each viewer once: a project's first open after it is created
//                     can reload the page, and a take must not meet that
//   job               wait for the newest Segment & Quantify run to finish and be added to
//                     the project (take 40 films its start; take 50 its result)
//
// Run from the work dir (where playwright is); stubs.mjs is beside this file.
import { chromium } from "playwright";
import stubs from "./stubs.mjs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8796}`;
const [step, ...args] = process.argv.slice(2);

if (step === "job") {
  // the newest run, waited for until it is done and added to the project
  for (let i = 0; i < 1800; i++) {
    const all = (await (await fetch(`${APP}/plugins/segquant/api/jobs`)).json()).jobs || [];
    const j = all.filter((x) => x.kind === "segment").sort((a, b) => (b.createdAt || 0) - (a.createdAt || 0))[0];
    if (!j) throw new Error("job: there is no run");
    if (["failed", "cancelled", "interrupted"].includes(j.state)) throw new Error(`job ${j.id}: ${j.state} ${j.error || ""}`);
    if (j.state === "done" && j.attached?.state === "attached") {
      console.log("job", j.id, "cells", j.files?.cells_count, "steps", JSON.stringify(j.steps));
      process.exit(0);
    }
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error("job: still running after 30 min");
}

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
  await page.waitForSelector(".plx-explorer-name");
  if (!(await name(F).count())) await page.locator(".plx-explorer-crumb").filter({ hasText: /^images$/ }).last().click();
  await name(F).dblclick();
  await name(`${F}.ome.tif`).click();
  await page.click(".plx-explorer-primary");
  await page.waitForURL(new RegExp(`/${id}$`), { timeout: 120000 });
  await ready();
} else if (step === "warm") {
  for (const u of args) await ready(u);
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
await b.close();
