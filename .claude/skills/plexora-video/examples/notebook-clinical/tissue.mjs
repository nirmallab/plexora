// node tissue.mjs  -- View in tissue pressed on the open step (prep.mjs fold <key> <tool> opens one), from the work dir: its labels
// are then on every image of the dataset, for the takes filmed in the viewer.
import { chromium } from "playwright";
import fs from "node:fs";
import stubs from "./stubs.mjs";
const ids = JSON.parse(fs.readFileSync("ids.json")), APP = "http://127.0.0.1:" + (process.env.PV_PORT || 8797);
const b = await chromium.launch({ channel: "chrome", headless: true }), p = await (await b.newContext({ viewport: { width: 1920, height: 1080 } })).newPage();
await stubs(p); await p.goto(`${APP}/plugins/scimap/notebook/${ids.crc}`, { timeout: 90000 }); await p.waitForSelector(".sm-cell[data-cell]", { timeout: 90000 }); await p.waitForTimeout(4500);
await p.locator("button", { hasText: /^\s*View in tissue\s*$/ }).locator("visible=true").last().click();
await p.waitForURL(/tool=cell_explorer/, { timeout: 90000 }); await p.waitForTimeout(12000);
console.log("tissue", p.url()); await b.close();
