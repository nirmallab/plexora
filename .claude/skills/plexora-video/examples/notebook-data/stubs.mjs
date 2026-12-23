// Privacy and quiet for the notebook data video (record.mjs and prep.mjs call this before the
// page loads). Nothing here changes what Plexora computes or shows from the data.
//  - Every request that is not to this machine is aborted: nothing leaves the Mac while
//    filming (no telemetry, no update check, no fonts or videos from outside).
//  - /fs_places: the hostname blanked and Home set to the demo folder (a file browser
//    opened by mistake would otherwise say "on <machine>").
//  - The clipboard is allowed, so "Copy the SCIMAP Pro call" really copies.
export const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraNotebookData";

export default async function stubs(page) {
  const origin = `http://127.0.0.1:${process.env.PV_PORT || 8791}`;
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
}
