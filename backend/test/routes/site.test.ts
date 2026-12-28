/** POST /v1/telemetry/site: only the site's own totals, and nothing about who. */
import { env } from 'cloudflare:test';
import { beforeEach, describe, expect, it } from 'vitest';

import { dayOf, type Env } from '../../src/env';
import worker from '../../src/index';
import { resetLimits } from '../../src/telemetry/limiter';
import { siteRows } from '../../src/telemetry/site';
import { admin, BASE, seconds, setBudget } from './helpers';

const db = () => env.TELEMETRY_DB;
const rows = async () => (await db().prepare('SELECT * FROM site_day ORDER BY event, name').all<Record<string, unknown>>()).results;

function send(body: unknown, headers: Record<string, string> = {}, overrides: Partial<Env> = {}) {
  const request = new Request(`${BASE}/v1/telemetry/site`, {
    method: 'POST',
    headers: { Origin: 'https://plexoraapp.com', 'Content-Type': 'text/plain', 'User-Agent': 'Mozilla/5.0', 'CF-Connecting-IP': '203.0.113.9', ...headers },
    body: typeof body === 'string' ? body : JSON.stringify(body),
  }) as Request<unknown, CfProperties>;
  return worker.fetch(request, { ...env, ...overrides } as Env, { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext);
}

beforeEach(async () => {
  resetLimits();
  await db().prepare('DELETE FROM site_day').run();
});

describe('what is taken', () => {
  it('keeps the known names and the shape of a page of the site', () => {
    expect(siteRows([
      ['view', '/', 1], ['view', '/docs/reference/python-api/view_state', 2], ['arrival', 'search', 1], ['download', 'macos', 1],
      ['search', 'nothing', 1], ['missing', 'page', 1], ['view', '/', 1],
    ])).toEqual([
      { event: 'view', name: '/', n: 2 }, { event: 'view', name: '/docs/reference/python-api/view_state', n: 2 }, { event: 'arrival', name: 'search', n: 1 },
      { event: 'download', name: 'macos', n: 1 }, { event: 'search', name: 'nothing', n: 1 }, { event: 'missing', name: 'page', n: 1 },
    ]);
  });

  it('drops everything else', () => {
    for (const entry of [
      ['view', '/docs?q=patient', 1], ['view', '/docs#x', 1], ['view', '/Users/someone/x.tif', 1], ['view', '//evil', 1], ['view', '/a b', 1], ['view', 'docs', 1],
      ['view', `/${'a'.repeat(120)}`, 1], ['search', 'CD8 slide 12', 1], ['arrival', 'https://lab.example/x', 1], ['constructor', 'name', 1],
      ['toString', 'x', 1], ['download', 'macos', 0], ['download', 'macos', 1.5], ['download', 'macos', '1'], ['download'], 'view', null, {},
    ]) expect(siteRows([entry]), JSON.stringify(entry)).toEqual([]);
    expect(siteRows('x')).toEqual([]);
    expect(siteRows([['download', 'linux', 1e9]])).toEqual([{ event: 'download', name: 'linux', n: 50 }]);
  });
});

describe('POST /site', () => {
  it('adds to the totals of the day, and the row says nothing about who', async () => {
    expect((await send({ v: 1, counts: [['view', '/docs', 1], ['arrival', 'direct', 1]] })).status).toBe(202);
    expect((await send({ v: 1, counts: [['view', '/docs', 2]] }, { 'CF-Connecting-IP': '198.51.100.4' })).status).toBe(202);
    const day = dayOf(seconds());
    expect(await rows()).toEqual([
      { day, site: 'docs', event: 'arrival', name: 'direct', n: 1 },
      { day, site: 'docs', event: 'view', name: '/docs', n: 3 },
    ]);
  });

  it('answers only the site itself, and skips crawlers', async () => {
    const one = { v: 1, counts: [['view', '/', 1]] };
    for (const Origin of ['https://evil.example', 'https://plexoraapp.com.evil.example', 'http://plexoraapp.com', 'null', 'https://viewer.plexoraapp.com']) {
      expect((await send(one, { Origin })).status, Origin).toBe(403);
    }
    expect((await send(one, { 'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1)' })).status).toBe(202);
    expect(await rows()).toEqual([]);
    expect((await send(one, { Origin: 'http://127.0.0.1:8700' }, { TELEMETRY_WEB_ORIGINS: 'http://127.0.0.1:8700' })).status).toBe(202);
    expect((await rows()).map((r) => r.site)).toEqual(['test']);
  });

  it('refuses a bad or large body and a flood', async () => {
    expect((await send('{')).status).toBe(400);
    expect((await send('x'.repeat(9000))).status).toBe(413);
    expect((await send({ counts: [] })).status).toBe(202);
    resetLimits();
    const tight = { SITE_LIMIT_PER_HOUR: '1' } as Partial<Env>;
    expect((await send({ counts: [['view', '/', 1]] }, {}, tight)).status).toBe(202);
    expect((await send({ counts: [['view', '/', 1]] }, {}, tight)).status).toBe(429);
  });

  it('stops growing at a thousand pages a day, and still counts the pages it has', async () => {
    const day = dayOf(seconds());
    await db().prepare(
      `WITH RECURSIVE i(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM i WHERE x < 1000)
       INSERT INTO site_day SELECT ?1, 'docs', 'view', '/p' || x, 1 FROM i`,
    ).bind(day).run();
    await send({ counts: [['view', '/new', 1], ['view', '/p7', 1], ['download', 'linux', 1]] });
    const kept = await rows();
    expect(kept.find((r) => r.name === '/new')).toBeUndefined();
    expect(kept.find((r) => r.name === '/p7')?.n).toBe(2);
    expect(kept.find((r) => r.event === 'download')?.n).toBe(1);
  });

  it('gives way to the counts of the apps when the budget is short', async () => {
    await setBudget(dayOf(seconds()), 32000);
    expect((await send({ counts: [['view', '/', 1]] })).status).toBe(503);
    expect(await rows()).toEqual([]);
  });

  it('shows on the console', async () => {
    await send({ counts: [['view', '/docs/plugins', 4], ['arrival', 'ai', 2], ['download', 'windows', 1], ['search', 'nothing', 1], ['search', 'found', 3]] });
    const json = await (await admin('/admin/site')).json<Record<string, any>>();
    expect(json.pages).toEqual([{ name: '/docs/plugins', n: 4 }]);
    expect(json.arrivals).toEqual([{ name: 'ai', n: 2 }]);
    expect(json.daily.at(-1)).toEqual({ day: dayOf(seconds()), views: 4, arrivals: 2 });
    const html = await (await admin('/admin/site', { headers: { Accept: 'text/html' } })).text();
    for (const text of ['/docs/plugins', 'AI assistant', 'Windows', '25% found nothing']) expect(html).toContain(text);
  });
});
