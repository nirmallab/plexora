// What the site counts about its own use: page views, where a visit came
// from, downloads, and searches that found nothing. Totals only. No cookie,
// nothing stored in the browser, no id, no search text and no address of a
// page that does not exist; the service adds the numbers to the day's totals
// (backend/src/telemetry/site.ts), and docs/TELEMETRY.md says the same.
//
// Only the published site counts: never a local or preview build, never with
// Do Not Track or Global Privacy Control, never a scripted browser.

const endpoint = 'https://analytics.plexoraapp.com/v1/telemetry/site';
const publishedHosts = ['plexoraapp.com', 'www.plexoraapp.com'];

export type SiteEvent = 'view' | 'arrival' | 'download' | 'copy' | 'open' | 'search' | 'missing';

const waiting = new Map<string, number>();
let listening = false;

function allowed(): boolean {
  const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
  return (
    publishedHosts.includes(window.location.hostname) &&
    nav.doNotTrack !== '1' &&
    nav.globalPrivacyControl !== true &&
    nav.webdriver !== true
  );
}

function send() {
  if (waiting.size === 0) return;
  const counts = [...waiting].map(([key, n]) => [...key.split(' '), n]);
  waiting.clear();
  // A simple request, so there is no preflight, and no answer to read.
  // `keepalive` lets it finish after the page is gone.
  fetch(endpoint, {
    method: 'POST',
    mode: 'no-cors',
    credentials: 'omit',
    keepalive: true,
    headers: { 'Content-Type': 'text/plain' },
    body: JSON.stringify({ v: 1, counts }),
  }).catch(() => {});
}

/** Adds one. Sent together when the page is hidden or left. */
export function count(event: SiteEvent, name: string) {
  if (!allowed()) return;
  if (!listening) {
    listening = true;
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') send();
    });
    window.addEventListener('pagehide', send);
  }
  const key = `${event} ${name}`;
  waiting.set(key, (waiting.get(key) ?? 0) + 1);
  if (waiting.size >= 30) send();
}

const sources: [string, RegExp][] = [
  ['app', /^(viewer\.plexoraapp\.com|localhost|127\.0\.0\.1)$/],
  ['biocognia', /(^|\.)biocognia\.com$/],
  ['ai', /(^|\.)(chatgpt\.com|openai\.com|claude\.ai|perplexity\.ai|gemini\.google\.com|copilot\.microsoft\.com)$/],
  ['search', /(^|\.)(google\.[a-z.]+|bing\.com|duckduckgo\.com|yahoo\.com|ecosia\.org|baidu\.com|yandex\.[a-z]+|kagi\.com|search\.brave\.com)$/],
  ['code', /(^|\.)(github\.com|pypi\.org)$/],
];

/** What kind of site a visit came from, never which address. Null when it is this site. */
export function arrivedFrom(referrer: string, own: string): string | null {
  if (!referrer) return 'direct';
  let host: string;
  try {
    host = new URL(referrer).hostname;
  } catch {
    return 'other';
  }
  if (host === own) return null;
  return sources.find(([, pattern]) => pattern.test(host))?.[0] ?? 'other';
}
