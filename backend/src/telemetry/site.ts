/**
 * POST /v1/telemetry/site: what the documentation site (plexoraapp.com) counts
 * about its own use, added to the day's totals.
 *
 * Nothing here says who: there is no id in the request, and the address and
 * the browser's name are used to refuse floods and crawlers and are not kept.
 * A name is one of a fixed list, or for a page view a path of the site's shape.
 */
import { Hono } from 'hono';

import { exactOrigin, extraOrigins } from '../cors';
import { dayOf, type Env, knob, nowSeconds } from '../env';
import { type AppEnv, NO_STORE } from '../http';
import { addPending, currentState, forceStop, isQuotaError } from './budget';
import { addressLimit } from './limiter';
import { BodyTooLarge, readBody } from './store';

/** The sites that may count, and the name each is stored under. */
const SITES: Record<string, string> = { 'https://plexoraapp.com': 'docs', 'https://www.plexoraapp.com': 'docs' };

const NAMES: Record<string, ReadonlySet<string>> = {
  arrival: new Set(['direct', 'search', 'ai', 'code', 'app', 'biocognia', 'other']),
  download: new Set(['macos', 'windows', 'linux']),
  copy: new Set(['install-command']),
  open: new Set(['web-app', 'account']),
  search: new Set(['found', 'nothing']),
  missing: new Set(['page']),
};
const PATH_RE = /^\/(?:[a-z0-9_-]+(?:\/[a-z0-9_-]+)*)?$/;
const BOT_RE = /bot|crawl|spider|slurp|headless|lighthouse|preview|python|curl|wget/i;

const MAX_BYTES = 8192;
const MAX_ROWS = 40;
const MAX_N = 50;
/** Different pages stored in a day, so made-up paths cannot grow the table without end. */
const MAX_PAGES = 1000;

export interface SiteRow {
  event: string;
  name: string;
  n: number;
}

export function siteRows(counts: unknown): SiteRow[] {
  if (!Array.isArray(counts)) return [];
  const rows = new Map<string, SiteRow>();
  for (const entry of counts.slice(0, MAX_ROWS)) {
    if (!Array.isArray(entry)) continue;
    const [event, name, n] = entry as unknown[];
    if (typeof event !== 'string' || typeof name !== 'string' || !Number.isInteger(n) || (n as number) < 1) continue;
    const known = event === 'view' ? name.length <= 120 && PATH_RE.test(name)
      : Object.prototype.hasOwnProperty.call(NAMES, event) && NAMES[event]!.has(name);
    if (!known) continue;
    const key = `${event} ${name}`;
    rows.set(key, { event, name, n: Math.min(MAX_N, (rows.get(key)?.n ?? 0) + (n as number)) });
  }
  return [...rows.values()];
}

/** The site an origin counts for; an extra origin (staging, development) counts apart. */
function siteOf(origin: string | undefined, env: Env): string | null {
  if (!origin || exactOrigin(origin) === null) return null;
  if (Object.prototype.hasOwnProperty.call(SITES, origin)) return SITES[origin]!;
  return extraOrigins(env.TELEMETRY_WEB_ORIGINS).includes(origin) ? 'test' : null;
}

const allowed = addressLimit('SITE_LIMIT_PER_HOUR');

export const site = new Hono<AppEnv>();

const reply = (status: 202 | 400 | 403 | 413 | 429 | 503) => new Response(null, { status, headers: NO_STORE });

site.post('/', async (c) => {
  const name = siteOf(c.req.header('Origin'), c.env);
  if (!name) return reply(403);
  if (BOT_RE.test(c.req.header('User-Agent') ?? '')) return reply(202);
  if (Number(c.req.header('Content-Length') ?? '0') > MAX_BYTES) return reply(413);
  const now = nowSeconds();
  if (!(await allowed(c.env, c.req.header('CF-Connecting-IP'), now))) return reply(429);
  // The apps' counts come first: past the first thresholds the site stops counting for the day.
  const state = await currentState(c.env, now);
  if (state !== 'ok' && state !== 'warn') return reply(503);

  let rows: SiteRow[];
  try {
    const body: unknown = JSON.parse(new TextDecoder().decode(await readBody(c.req.raw, MAX_BYTES, MAX_BYTES)));
    rows = siteRows((body as { counts?: unknown } | null)?.counts);
  } catch (error) {
    return reply(error instanceof BodyTooLarge ? 413 : 400);
  }
  if (rows.length === 0) return reply(202);
  try {
    const result = await c.env.TELEMETRY_DB.prepare(
      `INSERT INTO site_day (day, site, event, name, n)
       SELECT ?1, ?2, json_extract(value, '$.event'), json_extract(value, '$.name'), json_extract(value, '$.n')
       FROM json_each(?3) v
       WHERE json_extract(value, '$.event') <> 'view'
          OR EXISTS (SELECT 1 FROM site_day s WHERE s.day = ?1 AND s.site = ?2 AND s.event = 'view' AND s.name = json_extract(v.value, '$.name'))
          OR (SELECT COUNT(*) FROM site_day s WHERE s.day = ?1 AND s.site = ?2 AND s.event = 'view') < ?4
       ON CONFLICT (day, site, event, name) DO UPDATE SET n = n + excluded.n`,
    ).bind(dayOf(now), name, JSON.stringify(rows), MAX_PAGES).run();
    addPending('d1_rows_read', result.meta.rows_read ?? 0);
    addPending('d1_rows_written', result.meta.rows_written ?? 0);
  } catch (error) {
    if (isQuotaError(error)) forceStop(now);
    return reply(503);
  }
  return reply(202);
});
