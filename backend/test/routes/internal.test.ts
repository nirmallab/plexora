/** /internal/*: the door, the pages, and the two writes. */
import { env, SELF } from 'cloudflare:test';
import { beforeEach, describe, expect, it } from 'vitest';

import { dayOf, type Env } from '../../src/env';
import worker from '../../src/index';
import { tick } from '../../src/telemetry/cron';
import { VECTORS } from '../../src/telemetry/schema';
import { BASE, count, customerBatch, hexId, release, sampleBatch, seconds, tokenFor, upload } from './helpers';

const DAY = 86400;
const db = () => env.TELEMETRY_DB;
const today = dayOf(seconds());

const call = (path: string, init: RequestInit = {}, secret: string | null = 'test-internal') =>
  SELF.fetch(`${BASE}/internal${path}`, { ...init, headers: { ...(secret === null ? {} : { 'X-Internal-Secret': secret }), 'Content-Type': 'application/json' } });
const get = async (path: string) => {
  const response = await call(path);
  expect(response.status, path).toBe(200);
  return (await response.json()) as Record<string, any>;
};
const post = (path: string, body: unknown) => call(path, { method: 'POST', body: JSON.stringify(body) });

async function pages(path: string) {
  const rows: Record<string, any>[] = [];
  let after = '';
  for (let i = 0; i < 50; i += 1) {
    const page = await get(`${path}${path.includes('?') ? '&' : '?'}limit=1${after}`);
    expect(page.rows.length).toBeLessThanOrEqual(1);
    rows.push(...page.rows);
    if (page.next === null) return rows;
    after = `&after=${encodeURIComponent(page.next)}`;
  }
  throw new Error('the pages do not end');
}

async function seed(): Promise<{ customer: string; staff: string }> {
  await release();
  const [customer, staff] = [hexId('1a'), hexId('2a')];
  expect((await upload(customerBatch(customer), await tokenFor(customer))).status).toBe(202);
  expect((await upload(sampleBatch(staff), await tokenFor(staff))).status).toBe(202);
  for (let i = 0; i < 12; i += 1) await tick(env, seconds() + DAY);
  return { customer, staff };
}

describe('the door', () => {
  const paths = ['/facts/install_day?day=2026-01-01', '/installs', '/milestones', '/status', '/catalogue', '/markers', '/markers/cd3', '/markers.export', '/nothing'];

  it('answers as a path that does not exist, without the secret, with a wrong one, and when none is set', async () => {
    const nowhere = await (await SELF.fetch(`${BASE}/nowhere`)).text();
    for (const path of paths) {
      for (const secret of [null, '', 'wrong', 'unset', 'test-interna']) {
        const response = await call(path, {}, secret);
        expect([response.status, await response.text()], `${path} ${secret}`).toEqual([404, nowhere]);
      }
    }
    expect((await call('/erase', { method: 'POST', body: '{}' }, null)).status).toBe(404);
    for (const INTERNAL_SECRET of ['', undefined]) {
      for (const given of ['', 'unset', 'undefined']) {
        const response = await worker.fetch(
          new Request(`${BASE}/internal/status`, { headers: { 'X-Internal-Secret': given } }) as Request<unknown, CfProperties>,
          { ...env, INTERNAL_SECRET } as Env,
          { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext,
        );
        expect(response.status).toBe(404);
      }
    }
  });

  it('does not take the admin token for it', async () => {
    const response = await SELF.fetch(`${BASE}/internal/status`, { headers: { Authorization: 'Bearer test-admin' } });
    expect(response.status).toBe(404);
  });
});

describe('reading', () => {
  it('gives an install-day with the facts its class is made of, whatever the class', async () => {
    const { customer, staff } = await seed();
    const { rows, next } = await get(`/facts/install_day?day=${today}`);
    expect(next).toBeNull();
    expect(rows).toHaveLength(2);
    const mine = rows.find((r: any) => r.install_id === customer);
    expect(Object.keys(mine).sort()).toEqual(
      ['day', 'install_id', 'version', 'install_kind', 'launch_mode', 'deployment', 'os', 'country', 'license_tier', 'mode', 'build_class',
        'run_class', 'internal', 'ephemeral', 'sessions', 'active_minutes', 'datasets_opened', 'own_datasets', 'qualifying_actions',
        'workflows_completed', 'errors', 'crashed'].sort(),
    );
    expect(mine).toMatchObject({ build_class: 'released', run_class: 'interactive', internal: 0, ephemeral: 0 });
    expect(rows.find((r: any) => r.install_id === staff)).toMatchObject({ build_class: 'development', run_class: 'automation', internal: 1 });
  });

  it('pages every table by its key, each row once', async () => {
    await seed();
    for (const table of ['install_day', 'feature_day', 'flow_day', 'dataset_day', 'decision_day', 'error_day', 'friction_day']) {
      const whole = (await get(`/facts/${table}?day=${today}`)).rows;
      expect(whole.length, table).toBeGreaterThan(1);
      expect(await pages(`/facts/${table}?day=${today}`), table).toEqual(whole);
    }
    expect(await pages('/milestones')).toEqual((await get('/milestones')).rows);
    expect(await pages('/installs')).toHaveLength(2);
    expect((await call('/facts/batches?day=2026-01-01')).status).toBe(404);
    expect((await call('/facts/toString?day=2026-01-01')).status).toBe(404);
    expect((await call('/facts/install_day')).status).toBe(400);
    expect((await call('/installs?after=zzz')).status).toBe(400);
  });

  it('looks installs up by id', async () => {
    const { customer } = await seed();
    const { rows } = await get(`/installs?ids=${customer},${'0'.repeat(32)}`);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toMatchObject({ install_id: customer, days_active: 1, build_class: 'released', internal: 0, ephemeral: 0 });
    expect((await call('/installs?ids=x')).status).toBe(400);
  });

  it('says how far the facts reach and what they are made with', async () => {
    expect(await get('/status')).toMatchObject({ folded_through: null });
    await seed();
    expect(await get('/status')).toEqual({
      folded_through: today, vectors: VECTORS.fingerprint, rejected: 0, unknown: 0, refolded: [],
      classes: { customer: 1, ephemeral: 0, internal: 1, development: 0, automation: 0 },
    });
    await db().prepare('INSERT INTO replay_queue VALUES (?1, 0)').bind(today).run();
    for (let i = 0; i < 4; i += 1) await tick(env, seconds() + DAY);
    expect((await get('/status')).refolded).toMatchObject([{ day: today }]);
    expect(await get('/catalogue')).toEqual(VECTORS.catalogue);
  });

  it('counts what the allowlist refused', async () => {
    const id = hexId('3a');
    const batch = customerBatch(id);
    batch.client.hostname = 'x';
    (batch.events.find((e) => e.type === 'feature.use') as any).rows.push({ k: 'n', d: {}, n: -1 });
    await upload(batch, await tokenFor(id));
    expect(await count('ingest_refusals', `version = '0.0.25' AND rejected = 1 AND unknown = 1`)).toBe(1);
    expect(await get('/status')).toMatchObject({ rejected: 1, unknown: 1 });
  });
});

describe('marker review', () => {
  beforeEach(async () => {
    for (const [key, reporters, seen] of [['aaa', 1, today], ['bbb', 4, today], ['ccc', 5, '2026-01-01']] as const) {
      await db().prepare(`INSERT OR REPLACE INTO marker_candidates (norm_key, first_seen, last_seen, reporters, occurrences, taught_as) VALUES (?1, ?2, ?2, ?3, ?3, 'm:x')`).bind(key, seen, reporters).run();
      await db().prepare('INSERT OR REPLACE INTO marker_spellings VALUES (?1, ?2, 1)').bind(key, key.toUpperCase()).run();
      await db().prepare(`INSERT OR REPLACE INTO marker_reporters VALUES (?1, 'r', '2026-01', NULL)`).bind(key).run();
    }
  });

  it('lists what most installs met lately first, in pages', async () => {
    const { rows } = await get('/markers?status=new');
    expect(rows.map((r: any) => r.norm_key)).toEqual(['bbb', 'aaa', 'ccc']);
    expect(rows[0]).toMatchObject({ reporters: 4, spellings: [{ spelling: 'BBB', n: 1 }], contexts: [] });
    expect((await pages('/markers?status=new')).map((r) => r.norm_key)).toEqual(['bbb', 'aaa', 'ccc']);
    expect((await call('/markers?status=nope')).status).toBe(400);
  });

  it('records a decision, and exports the proposals', async () => {
    expect((await post('/markers/aaa', { status: 'proposed_alias', by: 'reviewer' })).status).toBe(400);
    expect((await post('/markers/aaa', { status: 'proposed_alias', resolved_id: 'm:cd3' })).status).toBe(400);
    expect((await post('/markers/zzz', { status: 'deferred', by: 'reviewer' })).status).toBe(404);
    const done = await post('/markers/aaa', { status: 'proposed_alias', resolved_id: 'm:cd3', notes: 'clone name', by: 'reviewer' });
    expect(await done.json()).toMatchObject({ norm_key: 'aaa', status: 'proposed_alias', resolved_id: 'm:cd3', reviewed_by: 'reviewer' });
    expect((await get('/markers.export')).proposals).toMatchObject([{ norm_key: 'aaa', approved_by: 'reviewer', status: 'proposed_alias', resolved_id: 'm:cd3', spellings: [{ spelling: 'AAA' }] }]);
    expect((await get('/markers/aaa')).notes).toBe('clone name');
  });

  it('blocking a key keeps the key and nothing of what was sent', async () => {
    expect((await post('/markers/bbb', { status: 'blocked', by: 'reviewer' })).status).toBe(200);
    for (const table of ['marker_spellings', 'marker_reporters', 'marker_contexts']) expect(await count(table, `norm_key = 'bbb'`), table).toBe(0);
    expect(await db().prepare(`SELECT status, taught_as FROM marker_candidates WHERE norm_key = 'bbb'`).first()).toEqual({ status: 'blocked', taught_as: null });
  });
});

describe('erase', () => {
  it('removes the install’s days and milestones, and leaves the others', async () => {
    const { customer, staff } = await seed();
    expect(await (await post('/erase', { install_ids: [customer] })).json()).toMatchObject({ ok: true, batches: 1, milestones: 1, installs: 1 });
    for (const table of ['batches', 'fact_install_day', 'fact_feature_day', 'fact_decision', 'install_milestones']) {
      expect(await count(table, 'install_id = ?', customer), table).toBe(0);
      expect(await count(table, 'install_id = ?', staff), table).toBeGreaterThan(0);
    }
    expect(await count('installs', 'install_id = ? AND erased_at IS NOT NULL AND version IS NULL AND country IS NULL', customer)).toBe(1);
    for (const ids of [[], ['x'], 'x', Array(201).fill('0'.repeat(32))]) expect((await post('/erase', { install_ids: ids })).status).toBe(400);
  });
});
