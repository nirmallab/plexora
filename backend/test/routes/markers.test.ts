/** POST /v1/telemetry/markers: what may be stored, and that no row leads back to an install. */
import { env, SELF } from 'cloudflare:test';
import { describe, expect, it, vi } from 'vitest';

import { dayOf, type Env } from '../../src/env';
import worker from '../../src/index';
import { cleanName, filedUnder, markerKey } from '../../src/telemetry/markers';
import { adminPost, BASE, count, hexId, seconds, setBudget, tokenFor } from './helpers';

const db = () => env.TELEMETRY_DB;
const names = (...list: string[]) => list.map((name) => ({ name, key: markerKey(name), status: 'unresolved' }));
const body = (list: unknown[], extra: Record<string, unknown> = {}) => ({
  schema: 1, product: 'plexora', kb_version: '1.4.0', resolver_version: '3', modality: 'cycif', names: list, ...extra,
});

async function report(installId: string, payload: unknown, overrides: Partial<Env> = {}, headers: Record<string, string> = {}) {
  const request = new Request(`${BASE}/v1/telemetry/markers`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${await tokenFor(installId)}`, 'CF-Connecting-IP': '203.0.113.9', ...headers },
    body: JSON.stringify(payload),
  }) as Request<unknown, CfProperties>;
  return worker.fetch(request, { ...env, ...overrides } as Env, { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext);
}

describe('names', () => {
  it('keeps what marker names look like', () => {
    for (const name of ['CD45RA', 'CD3 (OKT3)', 'α-SMA', 'HLA-A/B/C', 'PD-L1', 'Ki-67', 'pan CK', 'CD4_AF488', 'γδ TCR', 'p-ERK1/2', "5'-NT", 'HLA-DR+', 'Mart 1', 'Foxp3 [236A/E7]', 'DAPI_12']) {
      expect(cleanName(name), name).not.toBeNull();
    }
    expect(cleanName('  CD45   RA ')).toBe('CD45 RA');
  });

  it('refuses dates, addresses, paths, URLs, files, identifiers and other text', () => {
    for (const name of [
      '2026-01-31', '31/01/2026', '1.2.24', '20260131', 'CD3 12 Jan 2026', '12Jan2026', 'Jan 12, 2026', 'CD3_2026_01_31',
      '10.0.0.12', 'a@b.org', 'aa:bb:cc:dd:ee', 'https://x.org/a', 'www.lab.org', 'images.hms.edu',
      '/Users/someone', '~/data', './x', 'C:/data', 'C:\\data', 'lab/projects/slide', '//server/share',
      'CD3.tif', 'sample.ome.tiff', 'counts.csv',
      'MRN 12', 'patient 7', '1234567', 'S123456', '123-456', '12 34 56',
      '<script>', 'CD3;DROP', 'CD3\u0000', '名前', '', '   ', '---', 'x'.repeat(41), 5, null,
    ]) {
      expect(cleanName(name), String(name)).toBeNull();
    }
  });

  it('keys a name as the knowledge base does', () => {
    expect(markerKey('CD-45 RA')).toBe('cd45ra');
    expect(markerKey('α-SMA')).toBe('αsma');
    expect(markerKey('ＣＤ３')).toBe('cd3');
  });

  it('files a name under its marker’s part, and never under what the name does not hold', () => {
    expect(filedUnder('03_ZNF831_AF488', 'znf831')).toBe('znf831');
    for (const sent of ['smith', 'ZNF831', 'z', '488', '', 7, undefined]) expect(filedUnder('03_ZNF831_AF488', sent), String(sent)).toBe('03znf831af488');
  });
});

describe('POST /markers', () => {
  it('needs an install token and a well-formed body', async () => {
    const bare = await SELF.fetch(`${BASE}/v1/telemetry/markers`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body(names('CDX'))) });
    expect(bare.status).toBe(401);
    const id = hexId('m0');
    expect((await report(id, { ...body([]), schema: 2 })).status).toBe(400);
    expect((await report(id, body([], { product: 'other' }))).status).toBe(400);
    expect((await report(id, body(names(...Array.from({ length: 65 }, (_, i) => `CDX${i}`))))).status).toBe(400);
    expect((await report(id, body(names('CDX')), {}, { 'Content-Type': 'text/plain' })).status).toBe(415);
  });

  it('counts one install once per key, however often and however spelled it reports it', async () => {
    const [a, b] = [hexId('m1'), hexId('m2')];
    expect(await (await report(a, body([...names('Foo-X', 'CD3 2026-01-31')]))).json()).toEqual({ accepted: 1, dropped: 1 });
    await report(a, body(names('foo x')));
    await report(b, body([{ name: 'FOOX', key: 'something else', status: 'taught', taught_as: 'm:cd3' }], { product: 'scimappro', modality: 'made up' }));
    const row = await db().prepare(`SELECT * FROM marker_candidates WHERE norm_key = 'foox'`).first();
    expect(row).toMatchObject({ reporters: 2, occurrences: 3, taught_as: 'm:cd3', taught_reporters: 1, kb_version: '1.4.0', status: 'new', suggested_why: null });
    expect(await count('marker_candidates')).toBe(1);
    expect((await db().prepare(`SELECT spelling, n FROM marker_spellings ORDER BY spelling`).all()).results).toEqual([
      { spelling: 'FOOX', n: 1 }, { spelling: 'Foo-X', n: 1 }, { spelling: 'foo x', n: 1 },
    ]);
    expect((await db().prepare(`SELECT product, modality, n FROM marker_contexts ORDER BY product`).all()).results).toEqual([
      { product: 'plexora', modality: expect.any(String), n: 2 }, { product: 'scimappro', modality: '', n: 1 },
    ]);
  });

  it('leaves no row and no log line that names the install or joins two of its names', async () => {
    const lines: string[] = [];
    const spies = (['log', 'warn', 'error', 'info'] as const).map((level) => vi.spyOn(console, level).mockImplementation((...args) => void lines.push(args.join(' '))));
    const id = hexId('m3');
    await report(id, body(names('NameOne', 'NameTwo', 'NameThree')));
    spies.forEach((spy) => spy.mockRestore());
    expect(lines.join('\n')).not.toContain(id);

    for (const { name } of (await db().prepare(`SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE '\\_%' ESCAPE '\\' AND name NOT LIKE 'sqlite%'`).all<{ name: string }>()).results) {
      expect(JSON.stringify((await db().prepare(`SELECT * FROM ${name}`).all()).results), name).not.toContain(id);
    }
    // Three keys, three reporters: nothing says one install sent them.
    const reporters = (await db().prepare('SELECT reporter, first_month FROM marker_reporters').all<{ reporter: string; first_month: string }>()).results;
    expect(new Set(reporters.map((r) => r.reporter)).size).toBe(3);
    // Nor does a day, which would tie the rows of a quiet one together.
    expect(reporters.every((r) => /^\d{4}-\d{2}$/.test(r.first_month))).toBe(true);
    // The limit's own row is hashed for the day and for this use, unlike the registration's.
    const quota = (await db().prepare('SELECT ip_hash FROM register_quota').all<{ ip_hash: string }>()).results;
    expect(quota.every((q) => q.ip_hash.startsWith('markers:'))).toBe(true);
    expect(quota.map((q) => q.ip_hash.slice(8)).some((h) => reporters.some((r) => r.reporter === h))).toBe(false);
  });

  it('takes no more reports of a blocked or technical key', async () => {
    const id = hexId('m4');
    await report(id, body(names('Secretish')));
    await db().prepare(`UPDATE marker_candidates SET status = 'blocked'`).run();
    await db().prepare('DELETE FROM marker_spellings').run();
    expect((await report(hexId('m5'), body(names('Secretish', 'Channel 3')))).status).toBe(202);
    expect(await count('marker_spellings', `norm_key = 'secretish'`)).toBe(0);
    expect(await count('marker_candidates', `norm_key = 'secretish' AND reporters = 1`)).toBe(1);
    expect(await count('marker_candidates', `norm_key = 'channel3' AND suggested_why = 'technical'`)).toBe(1);
  });

  it('is limited per install and per address', async () => {
    const id = hexId('m6');
    const once = { MARKERS_PER_INSTALL_PER_DAY: '1' };
    expect((await report(id, body(names('AAA')), once)).status).toBe(202);
    const refused = await report(id, body(names('BBB')), once);
    expect(refused.status).toBe(429);
    expect(Number(refused.headers.get('Retry-After'))).toBeGreaterThan(0);
    expect(await count('marker_candidates')).toBe(1);
    expect((await report(hexId('m7'), body(names('BBB')), { MARKERS_PER_ADDRESS_PER_DAY: '2' })).status).toBe(429);
  });

  it('waits when the budget is low, is off without its key, and obeys a ceiling below standard', async () => {
    const id = hexId('m8');
    const refused = await report(id, body(names('AAA')), { ENVIRONMENT: 'production', MARKERS_HMAC_KEY: '' });
    expect(refused.status).toBe(503);
    await adminPost('/admin/api/client-config', { version: '*', level_max: 'anonymous' });
    expect(await (await report(id, body(names('AAA')))).json()).toEqual({ accepted: 0, dropped: 1 });
    await adminPost('/admin/api/client-config', { version: '*' });
    await setBudget(dayOf(seconds()), 40000 * 0.9);
    const { resetBudgetCache } = await import('../../src/telemetry/budget');
    resetBudgetCache();
    expect((await report(id, body(names('AAA')))).status).toBe(503);
    expect(await count('marker_candidates')).toBe(0);
  });
});
