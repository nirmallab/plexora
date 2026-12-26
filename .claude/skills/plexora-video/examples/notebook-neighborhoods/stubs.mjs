// Privacy and quiet for this video (record.mjs and prep.mjs call this before the
// page loads). Nothing here changes what Plexora computes or shows from the data.
//  - Every request that is not to this machine is aborted: nothing leaves the Mac while
//    filming (no telemetry, no update check, no fonts or videos from outside).
//  - /fs_places: the hostname blanked and Home set to the demo folder (a file browser
//    opened by mistake would otherwise say "on <machine>").
//  - The clipboard is allowed, so "Copy the SCIMAP Pro call" really copies.
//  - An image opened to gate carries the notebook's own note (noteGating, scimapWorkspace.js), as it does when
//    Gate on the image opened it: the viewer's return card, with its Done.
import fs from "node:fs";
export const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraCompare";

export default async function stubs(page) {
  const origin = `http://127.0.0.1:${process.env.PV_PORT || 8797}`;
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin }).catch(() => {});
  await page.route(/^https?:\/\/(?!127\.0\.0\.1|localhost)/, (route) => route.abort());
  await page.route("**/fs_places*", async (route) => {
    const r = await route.fetch();
    const j = await r.json();
    j.hostname = "";
    j.home = DEMO;
    await route.fulfill({ response: r, json: j });
  });
  await page.addInitScript(() => { window.open = () => null; });
  const nb = fs.existsSync("ids.json") ? JSON.parse(fs.readFileSync("ids.json", "utf8")).crc : null;
  const crops = fs.existsSync(DEMO + "/CRC") ? fs.readdirSync(DEMO + "/CRC").map((f) => f.match(/^(CRC_\w+?)\./)?.[1]).filter((v, i, a) => v && a.indexOf(v) === i).sort() : [];
  if (nb) await page.addInitScript(({ id, crops }) => {
    if (!/tool=gating/.test(location.search)) return;
    sessionStorage.setItem("plexora:scimap-gating", JSON.stringify({ notebook_id: id, title: "Dataset analysis",
      projects: crops, stage: null, step: null, at: Date.now(), markers_left_out: [] }));
  }, { id: nb, crops });
}
