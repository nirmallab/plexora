/** Folding past days again, from the rows that are still there or from the archive. */
import { env } from 'cloudflare:test';
import { beforeEach, describe, expect, it } from 'vitest';

import { dayOf, type Env } from '../../src/env';
import { tick } from '../../src/telemetry/cron';
import { FACT_TABLES } from '../../src/telemetry/facts';
import { ROLLUP_TABLES } from '../../src/telemetry/rollup';
import { adminPost, count, customerBatch, hexId, release, seconds, tokenFor, upload } from './helpers';
import { statementsIn } from './setup';

const DAY = 86400;
const db = () => env.TELEMETRY_DB;

async function seed(n: number, perInstall = 1): Promise<string[]> {
  const ids: string[] = [];
  for (let i = 0; i < n; i += 1) {
    const id = hexId(`${i}e`);
    ids.push(id);
    for (let j = 0; j < perInstall; j += 1) expect((await upload(customerBatch(id), await tokenFor(id))).status).toBe(202);
  }
  return ids;
}

async function drain(e: Env, now: number, max = 80): Promise<string[]> {
  const steps: string[] = [];
  for (let i = 0; i < max; i += 1) {
    const result = await tick(e, now);
    // A step with nothing to do says why, which is no fault.
    if (result.outcome !== 'skipped') expect(result.error).toBeUndefined();
    if (!result.step) return steps;
    steps.push(`${result.step}:${result.outcome}`);
  }
  throw new Error('maintenance did not settle');
}

async function snapshot() {
  const out: Record<string, unknown[]> = {};
  for (const table of [...ROLLUP_TABLES, ...Object.keys(FACT_TABLES), 'install_milestones', 'install_traffic']) {
    out[table] = (await db().prepare(`SELECT * FROM ${table} ORDER BY 1, 2, 3, 4`).all()).results;
  }
  return out;
}

const wipe = async () => {
  for (const table of [...ROLLUP_TABLES, ...Object.keys(FACT_TABLES), 'install_milestones', 'install_traffic']) await db().prepare(`DELETE FROM ${table}`).run();
};

beforeEach(() => release());

describe('replay', () => {
  it('rebuilds a purged day from its archive, exactly, over several parts and slices', async () => {
    const today = dayOf(seconds());
    await seed(3, 2);
    await drain({ ...env, EXPORT_SEGMENT_BYTES: '2500', EXPORT_PAGE_ROWS: '2' }, seconds() + DAY);
    const before = await snapshot();
    await drain(env, seconds() + 31 * DAY);
    expect(await count('batches', 'day = ?', today)).toBe(0);
    await wipe();

    await db().prepare('INSERT INTO replay_queue VALUES (?1, 0)').bind(today).run();
    const steps = await drain({ ...env, REPLAY_SLICE_ROWS: '1' }, seconds() + 31 * DAY);
    expect(steps.filter((s) => s === 'replay:running')).toHaveLength(5);
    expect(steps.slice(-3)).toEqual(['replay:done', 'facts:done', 'fold:done']);
    expect(await snapshot()).toEqual(before);
    expect(await count('replay_queue')).toBe(0);

    // The rows it brought back go again, and are never archived a second time.
    await drain(env, seconds() + 32 * DAY);
    expect(await count('batches', 'day = ?', today)).toBe(0);
    expect(await count('archives', 'period = ? AND verified_at IS NOT NULL AND records = 6', today)).toBe(1);
  });

  it('uses the rows that are still there, and is the same however often it runs', async () => {
    const today = dayOf(seconds());
    await seed(2);
    await drain(env, seconds() + DAY);
    const before = await snapshot();
    for (let i = 0; i < 2; i += 1) {
      const queued = await (await adminPost('/admin/api/replay', { from: '2026-01-01', to: '2099-01-01' })).json();
      // Today is not over, so the endpoint leaves it out; the queue takes it here.
      expect(queued).toMatchObject({ ok: true });
      await db().prepare('INSERT OR IGNORE INTO replay_queue VALUES (?1, 0)').bind(today).run();
      expect(await drain(env, seconds() + DAY)).toEqual(['replay:done', 'facts:done', 'fold:done']);
      expect(await snapshot()).toEqual(before);
    }
    expect((await db().prepare('SELECT days_active FROM installs LIMIT 1').first<{ days_active: number }>())!.days_active).toBe(1);
  });

  it('leaves the facts of a day it has nothing to fold from', async () => {
    const today = dayOf(seconds());
    await seed(1);
    await drain(env, seconds() + DAY);
    const before = await snapshot();
    await db().prepare('DELETE FROM batches').run();
    await db().prepare('DELETE FROM archives').run();
    await db().prepare('INSERT INTO replay_queue VALUES (?1, 0)').bind(today).run();
    for (let i = 0; i < 4; i += 1) await tick(env, seconds() + DAY);
    expect(await snapshot()).toEqual(before);
    expect(await count('replay_queue')).toBe(0);
    expect(await count('maintenance_log', `day = ? AND step IN ('facts', 'fold') AND state = 'done'`, today)).toBe(2);
  });

  it('does not bring back an install that was erased', async () => {
    const today = dayOf(seconds());
    const [gone, kept] = await seed(2);
    await drain(env, seconds() + DAY);
    await adminPost(`/admin/api/erase/${gone}`, {});
    await db().prepare('UPDATE installs SET erased_at = erased_at + 5 WHERE erased_at IS NOT NULL').run();
    await db().prepare('INSERT INTO replay_queue VALUES (?1, 0)').bind(today).run();
    await drain(env, seconds() + DAY);
    expect(await count('fact_install_day', 'install_id = ?', gone)).toBe(0);
    expect(await count('fact_install_day', 'install_id = ?', kept)).toBe(1);
  });

  it('registering a release moves its installs out of development, days already folded included', async () => {
    const id = hexId('ab');
    expect((await upload(customerBatch(id, { plexora_version: '0.0.99' }), await tokenFor(id))).status).toBe(202);
    await drain(env, seconds() + DAY);
    const classes = async () => (await db().prepare('SELECT DISTINCT class FROM rollup_perf_day').all<{ class: string }>()).results.map((r) => r.class);
    expect(await classes()).toEqual(['development']);
    expect((await adminPost('/admin/api/releases', { version: '0.0.99.dev1' })).status).toBe(400);
    expect(await (await adminPost('/admin/api/releases', { version: '0.0.99' })).json()).toMatchObject({ added: true });
    await db().prepare('INSERT OR IGNORE INTO replay_queue VALUES (?1, 0)').bind(dayOf(seconds())).run();
    await drain(env, seconds() + DAY);
    expect(await classes()).toEqual(['customer']);
  });
});

describe('the migration', () => {
  it('seeds the releases, queues the past days and can be run twice, before and after the old tables go', async () => {
    const run = async (sql: string) => { for (const statement of statementsIn(sql)) await db().prepare(statement).run(); };
    const id = hexId('aa');
    await db().prepare(`INSERT INTO installs (install_id, first_seen, last_seen, last_active_day, days_active) VALUES (?1, 0, 0, '2026-10-01', 3)`).bind(id).run();
    await db().prepare(
      `INSERT INTO batches (day, install_id, id, received, events, errors, bytes, priority_max, has_session, events_json, events_gz)
       VALUES ('2026-10-01', ?1, 'x', 0, 0, 0, 0, 0, 0, '[]', '')`,
    ).bind(id).run();
    await run(env.TEST_SCHEMA_SQL);
    await run(env.TEST_BACKFILL_SQL);
    await run(env.TEST_BACKFILL_SQL);
    expect(await count('releases', `version IN ('0.0.24', '0.0.50', '0.0.75')`)).toBe(3);
    expect(await count('install_traffic', 'install_id = ? AND ephemeral = 0', id)).toBe(1);
    expect(await count('replay_queue', `day = '2026-10-01'`)).toBe(1);
    await run(env.TEST_DROP_SQL);
    await run(env.TEST_DROP_SQL);
    expect(await count('releases')).toBeGreaterThan(40);
  });
});
