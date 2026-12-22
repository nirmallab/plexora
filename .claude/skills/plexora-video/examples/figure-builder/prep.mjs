// node prep.mjs <step> [args]  -- real work before and between takes, unfilmed,
// done through the app the way a user does it.
//
//   open <Folder>            home card -> Browse -> <Folder> -> <Folder>.ome.tif -> Open
//                            (creates project <folder lower-case>, image only)
//   attach <Folder>          /edit_config/<folder>: <Folder>_mask.ome.tif + <Folder>.csv, Save
//   warm <url> ...           open each viewer once: a project's first open after it is
//                            created can reload the page, and a take must not meet that
//   cex <url>                open Cell Explorer (⌘E) once and answer its first-open setup
//                            dialog (Continue), so take 75 meets the panel, not the dialog
//   pending <figure> <letter> print the note the canvas leaves for the viewer when a
//                            panel is opened there (Open Viewer): take 75 starts from it
//   figure                   print the id of the newest figure (the one take 30 made)
//   page <figure> <out dir>  the app's own exporter, PNG at 300 DPI, as page.png; and
//                            page.js: window.PAGE = {w_mm, h_mm, panels: [{letter, x_mm,
//                            y_mm, w_mm, h_mm}]} in reading order, for the result scene
//
// Run from the work dir (where playwright is); stubs.mjs is beside this file.
import { chromium } from "playwright";
import stubs from "./stubs.mjs";

const APP = `http://127.0.0.1:${process.env.PV_PORT || 8794}`;
const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraFigures";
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
  if (!(await name(F).count())) await page.locator(".plx-explorer-crumb").filter({ hasText: /^PlexoraFigures$/ }).last().click();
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
} else if (step === "cex") {
  await ready(args[0]);
  await page.mouse.move(1100, 600);
  await page.keyboard.press("Meta+e");
  const cont = page.locator("dialog[open] button", { hasText: /^Continue$/ });
  await cont.first().waitFor({ timeout: 30000 }).then(() => cont.first().click(), () => console.log("cex: no setup dialog"));
  await page.waitForTimeout(4000);
  if (await cont.count()) throw new Error("cex: the Cell Explorer setup dialog is still open");
} else if (step === "pending") {
  const [fig, letter] = args;
  const doc = (await (await fetch(`${APP}/plugins/figure_builder/api/figures/${fig}`)).json()).document;
  const placed = Object.values(doc.panels).filter((q) => q.placement)
    .sort((a, b) => (Math.abs(a.placement.y_mm - b.placement.y_mm) > 2 ? a.placement.y_mm - b.placement.y_mm
      : a.placement.x_mm - b.placement.x_mm));
  const q = placed["ABCDEFGH".indexOf(letter)];
  if (!q) throw new Error(`pending: no panel ${letter}`);
  process.stdout.write(JSON.stringify({ figure_id: fig, panel_id: q.panel_id, mode: "update",
    aspect: q.placement.w_mm / q.placement.h_mm, return_to: "canvas" }) + "\n");
  await b.close();
  process.exit(0);
} else if (step === "figure") {
  const r = await (await fetch(`${APP}/plugins/figure_builder/api/figures`)).json();
  const f = (r.figures || []).sort((a, b) => (a.created_at < b.created_at ? 1 : -1))[0];
  if (!f) throw new Error("figure: there is no figure");
  process.stdout.write(f.figure_id + "\n");
  await b.close();
  process.exit(0);
} else if (step === "page") {
  const [fig, out] = args;
  const api = `${APP}/plugins/figure_builder/api/figures/${fig}`;
  const doc = (await (await fetch(api)).json()).document;
  const start = await (await fetch(`${api}/export`, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ format: "png", dpi: 300, provenance: false }) })).json();
  if (!start.success) throw new Error(`page: ${JSON.stringify(start)}`);
  for (let i = 0; i < 240; i++) {
    const j = (await (await fetch(`${api}/export/${start.job_id}`)).json()).job;
    if (j.status === "done" || j.status === "finished" || j.status === "complete") break;
    if (j.status === "failed" || j.status === "error") throw new Error(`page: ${JSON.stringify(j)}`);
    await new Promise((r) => setTimeout(r, 500));
  }
  const fs = await import("node:fs"), path = await import("node:path"), cp = await import("node:child_process");
  const bytes = Buffer.from(await (await fetch(`${api}/export/${start.job_id}/download`)).arrayBuffer());
  fs.mkdirSync(out, { recursive: true });
  if (bytes[0] === 0x50 && bytes[1] === 0x4b) {          // a zip: the first page's PNG
    const zip = path.join(out, "page.zip"); fs.writeFileSync(zip, bytes);
    const name = cp.execSync(`unzip -Z1 "${zip}"`).toString().split("\n").find((n) => n.endsWith(".png"));
    fs.writeFileSync(path.join(out, "page.png"), cp.execSync(`unzip -p "${zip}" "${name}"`, { maxBuffer: 1 << 28 }));
    fs.unlinkSync(zip);
  } else {
    fs.writeFileSync(path.join(out, "page.png"), bytes);
  }
  const pg = doc.pages[0];
  const placed = Object.values(doc.panels).filter((p) => p.placement && (p.placement.page_id || pg.page_id) === pg.page_id)
    .map((p) => p.placement)
    .sort((a, b) => (Math.abs(a.y_mm - b.y_mm) > 2 ? a.y_mm - b.y_mm : a.x_mm - b.x_mm));
  const panels = placed.map((q, i) => ({ letter: "ABCDEFGH"[i], x_mm: q.x_mm, y_mm: q.y_mm, w_mm: q.w_mm, h_mm: q.h_mm }));
  fs.writeFileSync(path.join(out, "page.js"), "window.PAGE = " + JSON.stringify({ w_mm: pg.size_mm.w, h_mm: pg.size_mm.h, panels }) + ";\n");
  console.log("page", JSON.stringify(panels));
} else {
  throw new Error(`prep.mjs: unknown step ${step}`);
}
console.log("prep", step, ...args);
await b.close();
