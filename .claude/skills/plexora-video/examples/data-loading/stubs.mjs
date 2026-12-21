// Privacy and framing stubs for the data-loading video (record.mjs calls this
// before the page loads). Nothing here changes what Plexora imports or shows
// from the data; it only keeps this machine's identity off screen.
//  - /fs_places: blank the hostname (the explorer title said "on <host>") and
//    make Home the demo folder, so the explorer's sidebar "Home" is it.
//  - /list_dir: the explorer's first listing (the home folder, path "") is the
//    demo folder, so the explorer opens there instead of the scratch HOME.
export const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraDemo";

export default async function stubs(page) {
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
