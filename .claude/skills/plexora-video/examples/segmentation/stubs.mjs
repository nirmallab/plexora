// Privacy and framing stubs for the Segment & Quantify video (record.mjs calls this
// before the page loads). Nothing here changes what Plexora imports or shows
// from the data; it only keeps this machine's identity off screen.
//  - /fs_places: blank the hostname (the explorer title said "on <host>") and
//    make Home the demo folder, so the explorer's sidebar "Home" is it.
//  - /list_dir: the explorer's first listing (the home folder, path "") is the
//    demo folder, so the explorer opens there instead of the scratch HOME.
export const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraSegmentation/images";

import os from "node:os";

// Paths the tool's answers carry (the segmentation Python, the model cache) hold this
// machine's user name or the scratch HOME: shown as /Users/alex.
const HOME = os.homedir();
function scrub(text) {
  return text.split(HOME + "/").join("/Users/alex/")
    .replace(/\/(?:private\/)?tmp\/claude-[^"\\]*?\/home-[a-z]+/g, "/Users/alex");
}

export default async function stubs(page, cfg) {
  // Take 40 films the run to its end. When the run is added to the project the server
  // asks open viewers to reload (agent bridge "core reload"), and a reload ends a take:
  // that take does not hear the bridge. Take 50 opens the reloaded page.
  if (cfg?.name === "40-run") await page.route(/\/agent\/v1\/.*\/commands/, (route) => route.abort());
  await page.route("**/plugins/segquant/api/**", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const r = await route.fetch();
    const type = r.headers()["content-type"] || "";
    if (!type.includes("json")) return route.fulfill({ response: r });
    return route.fulfill({ response: r, body: scrub(await r.text()) });
  });
  await page.route("**/fs_places*", async (route) => {
    const r = await route.fetch();
    const j = await r.json();
    j.hostname = "";
    j.home = DEMO;
    await route.fulfill({ response: r, json: j });
  });
  await page.route("**/list_dir", async (route) => {
    const req = route.request();
    let body = {};
    try { body = JSON.parse(req.postData() || "{}"); } catch (e) {}
    const p = (body.path || "").trim();
    if (!body.node && (p === "" || p === "~")) {
      body.path = DEMO;
      return route.continue({ postData: JSON.stringify(body) });
    }
    return route.continue();
  });
}
