// Privacy and AI stubs for the Quality Control video (record.mjs and prep.mjs call this
// before the page loads). Nothing here changes what Plexora computes or shows from the
// data; it keeps this machine's identity and the account off screen, and spends nothing.
//  - /fs_places: blank the hostname (the explorer title said "on <host>") and make Home
//    the demo folder, so the explorer's sidebar "Home" is it.
//  - /list_dir: the explorer's first listing (the home folder, path "") is the demo
//    folder, so the explorer opens there instead of the scratch HOME.
//  - /ai/v1/balance: the AI panel's balance is a placeholder (2,480 credits), not the
//    account's; the estimates for this image are the server's own quotes.
//  - /ai/v1/runs (POST): refused, so no click can start a run or spend a credit.
export const DEMO = process.env.PLEXORA_DEMO_DIR || "/Users/Shared/PlexoraQC/Images";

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
  await page.route(/\/ai\/v1\/balance/, async (route) => {
    const r = await route.fetch();
    let j = {};
    try { j = await r.json(); } catch (e) {}
    j.available_credits = 2480;
    j.available_micro = 24800000;
    for (const k of ["member", "product", "org_id", "operation_id", "action_url"]) delete j[k];
    await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(j) });
  });
  await page.route(/\/ai\/v1\/runs(\?.*)?$/, (route) => route.request().method() === "POST"
    ? route.fulfill({ status: 403, contentType: "application/json", body: JSON.stringify({ error: "not in the film" }) })
    : route.continue());
}
