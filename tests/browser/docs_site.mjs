// What the documentation site counts about its own use (website/lib/count.ts),
// in a real browser: the built site (website/out) and a
// stand-in telemetry service, both on this machine. Prints
// JSON with `ok`, the checks and the counts sent.
//
//   npm run build --prefix website && node tests/browser/docs_site.mjs
import { execFileSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:https";
import { tmpdir } from "node:os";
import path from "node:path";
import { launch, REPO } from "./lib.mjs";

const OUT = path.join(REPO, "website", "out");
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml" };
const out = { checks: [], errors: [] };
const check = (name, ok, detail = {}) => {
    out.checks.push({ name, ok: Boolean(ok), ...detail });
    console.error(`${ok ? "ok  " : "FAIL"} ${name}`);
};

// One https server is both the site and the telemetry service: the browser is
// told every host is here. Requests a closing page sends are not seen by the
// driver's own interception, and those are the ones this is about.
const keys = mkdtempSync(path.join(tmpdir(), "pxdocs-"));
execFileSync("openssl", ["req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=plexoraapp.com",
                         "-keyout", path.join(keys, "key.pem"), "-out", path.join(keys, "cert.pem")], { stdio: "ignore" });
let sent = [];
const server = createServer({ key: readFileSync(path.join(keys, "key.pem")), cert: readFileSync(path.join(keys, "cert.pem")) }, (request, response) => {
    const url = new URL(request.url, `https://${request.headers.host}`);
    if (url.hostname === "analytics.plexoraapp.com") {
        const chunks = [];
        request.on("data", (chunk) => chunks.push(chunk));
        request.on("end", () => {
            sent.push({ url: url.pathname, method: request.method, headers: request.headers, body: JSON.parse(Buffer.concat(chunks).toString() || "null") });
            response.writeHead(202).end();
        });
        return;
    }
    let file = path.join(OUT, decodeURIComponent(url.pathname));
    if (existsSync(file) && statSync(file).isDirectory()) file = path.join(file, "index.html");
    const found = existsSync(file);
    if (!found) file = path.join(OUT, "404.html");
    response.writeHead(found ? 200 : 404, { "Content-Type": TYPES[path.extname(file)] || "application/octet-stream" }).end(readFileSync(file));
});
await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));

/** A browser on the site: `init` runs in every page first. */
async function visit(init, host = "plexoraapp.com") {
    sent = [];
    const browser = await launch({ args: [`--host-resolver-rules=MAP * 127.0.0.1:${server.address().port}`, "--ignore-certificate-errors"] });
    await browser.context.addInitScript(() => {
        // A driven browser says so, and the site then counts nothing.
        Object.defineProperty(Navigator.prototype, "webdriver", { get: () => false, configurable: true });
    });
    if (init) await browser.context.addInitScript(init);
    return { browser, page: await browser.context.newPage(), base: `https://${host}` };
}
/** Leave the page, and the totals of what was sent. */
async function counted({ page }) {
    await page.goto("about:blank");
    await page.waitForTimeout(300);
    const total = {};
    for (const { body } of sent) for (const [event, name, n] of body.counts) total[`${event} ${name}`] = (total[`${event} ${name}`] || 0) + n;
    return total;
}

try {
    const one = await visit();
    await one.page.goto(`${one.base}/`, { referer: "https://www.google.com/" });
    await one.page.waitForLoadState("networkidle");
    await one.page.click('a[href^="/docs/"]');
    await one.page.waitForFunction(() => location.pathname.startsWith("/docs"));
    const second = new URL(one.page.url()).pathname.replace(/\/$/, "");
    const search = async (words) => {
        await one.page.keyboard.press("Control+k");
        await one.page.fill('[role="dialog"] input', words);
        await one.page.waitForTimeout(3500);
        await one.page.keyboard.press("Escape");
        await one.page.waitForTimeout(400);
    };
    await search("install");
    await search("zzqqxxvv");
    await one.page.goto(`${one.base}/docs/patient-jane-doe/?q=secret`);
    await one.page.waitForLoadState("networkidle");
    await one.page.goto(`${one.base}/docs/getting-started/install-mac/?download=1`);
    await one.page.waitForTimeout(800);
    out.counts = await counted(one);
    out.requests = sent.map(({ headers, ...rest }) => ({ ...rest, origin: headers.origin, cookie: headers.cookie, type: headers["content-type"] }));
    const c = out.counts;
    check("page views, by page", c["view /"] === 1 && c[`view ${second}`] === 1 && c["view /docs/getting-started/install-mac"] === 1);
    check("a visit counts once, by the kind of site it came from", c["arrival search"] === 1, { arrivals: Object.keys(c).filter((k) => k.startsWith("arrival")) });
    check("a search counts whether it found anything", c["search found"] === 1 && c["search nothing"] === 1);
    check("a page that does not exist, and a download that started", c["missing page"] === 1 && c["download macos"] === 1);
    const said = JSON.stringify(out.requests);
    check("no search text, unknown address, referrer or cookie is sent",
          sent.length > 0 && !/zzqq|jane|secret|google/.test(said) && sent.every((r) => !r.headers.cookie && r.headers.origin === "https://plexoraapp.com"
              && r.headers["content-type"] === "text/plain"));
    check("nothing is kept in the browser", await (async () => {
        await one.page.goto(`${one.base}/`);
        const kept = await one.page.evaluate(() => ({ local: Object.keys(localStorage), session: Object.keys(sessionStorage), cookie: document.cookie }));
        out.kept = kept;
        return !kept.cookie && !JSON.stringify(kept).match(/count|arriv|plexora/i);
    })());
    await one.browser.close();

    for (const [name, init, host] of [
        ["Global Privacy Control turns it off", () => Object.defineProperty(Navigator.prototype, "globalPrivacyControl", { get: () => true })],
        ["Do Not Track turns it off", () => Object.defineProperty(Navigator.prototype, "doNotTrack", { get: () => "1" })],
        ["a copy of the site somewhere else counts nothing", null, "docs.example.org"],
    ]) {
        const quiet = await visit(init, host);
        await quiet.page.goto(`${quiet.base}/docs/`);
        await quiet.page.waitForLoadState("networkidle");
        await counted(quiet);
        check(name, sent.length === 0);
        await quiet.browser.close();
    }
} catch (error) {
    out.errors.push(String(error?.stack || error).slice(0, 1500));
}
out.ok = out.errors.length === 0 && out.checks.length === 9 && out.checks.every((c) => c.ok);
console.log(JSON.stringify(out, null, 1));
process.exit(out.ok ? 0 : 1);
