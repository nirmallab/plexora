// Stubs for the activation video (record.mjs calls this before the page loads).
//
// The scratch Plexora (serve.sh) starts unlicensed and cannot reach any licence platform.
// Every licence change on screen is answered here, in the browser, from what the real code
// said once (capture.py: GET /license/status's payload and SCIMAP Pro's card state for an
// activated, a connected and an offline licence, produced by the real code against a
// stand-in platform). Nothing reaches the real BioCognia platform; the real licences on
// this Mac are never read or written.
//
// video.json fields this reads:
//   "work": "@DIR@"                 the work dir (capture/, portal.json)
//   "licence": {"plexora": "free" | "pro" | "offline", "scimap": "free" | "licensed" | "offline"}
//                                   the state the take starts in
//   "portal": true                  a portal take: signed in as Alex (portal.json's cookie)
//
// App routes:
//   GET  /license/status                 the state's payload (free: the server's own answer)
//   POST /settings/license/activate      -> pro            POST /settings/license/install -> offline
//   POST /settings/license/connect       the portal's real pending code (portal.json), its link
//   POST /settings/license/connect/poll  pending (the take ends before the approval)
//   GET  /settings/license/account       Alex Rivera, alex@example.org, Example Lab (online);
//                                        offline: the client's own "could not reach" sentence
//                                        (Plexora 7bc8951c on no longer asks for an offline file)
//   GET  /ai/v1/balance                  0 credits (a placeholder: no gateway is asked)
//   GET  /plugins/scimap/api/status      the server's answer with the state's licence
//   POST /plugins/scimap/api/licence/activate -> licensed; .../install -> offline; .../check
// Privacy: paths under the scratch HOME read /Users/alex; window.open does nothing (Connect
// opens the portal link); every request that is not to this machine is aborted.
// Portal routes (the local worker, portal.sh): pages are served without their CSP (it
// refuses the kit's styles); API calls go without an Origin (wrangler dev refuses any);
// the masked keys' last four are the demo keys'; "Get licence file" is answered by the
// worker, its file named as capture.py's.
import fs from "node:fs";
import path from "node:path";

const KEYS = { plexora: "3HNA", scimappro: "Q5ME" };

export default async function stubs(page, cfg) {
  const W = cfg.work;
  const cap = (f) => JSON.parse(fs.readFileSync(path.join(W, "capture", f), "utf8"));
  const portal = fs.existsSync(path.join(W, "portal.json")) ? JSON.parse(fs.readFileSync(path.join(W, "portal.json"), "utf8")) : {};
  const state = { plexora: "free", scimap: "free", ...(cfg.licence || {}) };
  const PLX = { pro: cap("plexora-pro.json"), offline: cap("plexora-offline.json") };
  const SMP = { free: null, licensed: cap("scimap-licensed.json"), offline: cap("scimap-offline.json") };
  const json = (route, body, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
  const scrub = (text) => text.replace(/(?:\/private)?\/tmp\/claude-[^"'<\s]*?\/home(?=[\/"'<\s]|$)/g, "/Users/alex");

  // nothing leaves this machine
  await page.context().route(/^https?:\/\/(?!127\.0\.0\.1[:/])/, (route) => route.abort());
  await page.addInitScript(() => { window.open = () => null; });

  // the portal's CSP (hashed inline styles only) refuses the kit's overlay styles: its
  // pages are served without that header (only here, on the film's own browser)
  const noCsp = (r) => Object.fromEntries(Object.entries(r.headers()).filter(([k]) => k.toLowerCase() !== "content-security-policy"));
  await page.route(/127\.0\.0\.1:8799\/portal(\/|$)/, async (route) => {
    if (route.request().resourceType() !== "document") return route.continue();
    const r = await route.fetch({ maxRedirects: 0 });
    return route.fulfill({ response: r, headers: noCsp(r) });
  });

  // under `wrangler dev` the portal refuses every browser POST that carries an Origin
  // ("Cross-origin requests are not accepted.", a dev-only gap): send its API calls without one
  const noOrigin = (req) => Object.fromEntries(Object.entries(req.headers()).filter(([k]) => k.toLowerCase() !== "origin"));
  await page.route(/127\.0\.0\.1:8799\/portal\/api\//, async (route) => {
    // the browser puts Origin back on a continued request: fetch it ourselves without one
    const r = await route.fetch({ headers: noOrigin(route.request()) });
    return route.fulfill({ response: r });
  });

  if (cfg.portal) {
    await page.context().addCookies([{ name: "biocognia_session", value: portal.cookie, domain: "127.0.0.1", path: "/portal" }]);
    await page.route(/127\.0\.0\.1:8799\/portal\/licenses/, async (route) => {
      const r = await route.fetch();
      let html = await r.text();
      for (const [p, real] of Object.entries(portal.keys || {})) html = html.split(real.slice(-4)).join(KEYS[p]);
      return route.fulfill({ response: r, body: html, headers: noCsp(r) });
    });
    await page.route(/127\.0\.0\.1:8799\/portal\/api\/seats\/[^/]+\/offline/, async (route) => {
      const r = await route.fetch({ headers: noOrigin(route.request()) });
      const body = await r.json();
      if (body.filename) body.filename = body.filename.replace(/env_[0-9a-f]+/, "env_5f0e9d8c7b6a5f4e");
      return route.fulfill({ response: r, body: JSON.stringify(body) });
    });
    return;
  }

  // ---- Plexora's own licence
  await page.route(/\/license\/status(\?|$)/, async (route) => {
    if (state.plexora === "free") return route.continue();
    return json(route, { success: true, license: PLX[state.plexora] });
  });
  await page.route(/\/settings\/license\/activate$/, (route) => { state.plexora = "pro"; return json(route, { success: true, license: PLX.pro }); });
  await page.route(/\/settings\/license\/install$/, (route) => { state.plexora = "offline"; return json(route, { success: true, license: PLX.offline }); });
  await page.route(/\/settings\/license\/connect$/, (route) => json(route, {
    success: true, code: portal.code, interval: 5, expires_in: 900,
    verify_url: `https://account.biocognia.com/portal/activate?code=${portal.code}` }));
  await page.route(/\/settings\/license\/connect\/poll$/, (route) => json(route, { success: true, pending: true, retry_after: 5 }));
  await page.route(/\/settings\/license\/account$/, (route) => {
    if (state.plexora === "offline") {
      return json(route, { success: false, code: "unreachable", error: "Could not reach the BioCognia platform "
        + "(https://api.biocognia.com): URLError. A licence already on this machine keeps working." }, 502);
    }
    return json(route, { success: true, account: { email: "alex@example.org", name: "Alex Rivera",
                                                   org: { name: "Example Lab", kind: "institution" } } });
  });
  await page.route(/\/ai\/v1\/balance/, (route) => json(route, { success: true, available_credits: 0, member: {} }));

  // ---- SCIMAP Pro's card
  await page.route(/\/plugins\/scimap\/api\/status(\?|$)/, async (route) => {
    const r = await route.fetch();
    const body = await r.json();
    if (SMP[state.scimap] && body.status) body.status.licence = SMP[state.scimap];
    return route.fulfill({ response: r, body: JSON.stringify(body) });
  });
  await page.route(/\/plugins\/scimap\/api\/licence\/activate$/, (route) => { state.scimap = "licensed"; return json(route, { success: true, licence: SMP.licensed }); });
  await page.route(/\/plugins\/scimap\/api\/licence\/install$/, (route) => { state.scimap = "offline"; return json(route, { success: true, licence: SMP.offline }); });
  await page.route(/\/plugins\/scimap\/api\/licence\/check$/, async (route) => {
    if (!SMP[state.scimap]) return route.continue();
    return json(route, { success: true, licence: SMP[state.scimap] });
  });

  // ---- the scratch HOME never shows (Settings' Data panel lists its folders)
  await page.route(/127\.0\.0\.1:\d+\/settings(\/[^?]*)?(\?|$)/, async (route) => {
    if (/\/settings\/license\//.test(route.request().url())) return route.fallback();
    if (route.request().method() !== "GET") return route.continue();
    const r = await route.fetch();
    const type = r.headers()["content-type"] || "";
    if (!/json|html/.test(type)) return route.fulfill({ response: r });
    return route.fulfill({ response: r, body: scrub(await r.text()) });
  });
}
