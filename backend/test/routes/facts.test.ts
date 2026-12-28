/** The facts step: what one install's day adds up to, and the traffic class made from it. */
import { env } from 'cloudflare:test';
import { beforeEach, describe, expect, it } from 'vitest';

import { addDays, dayOf } from '../../src/env';
import { buildClass, CLASS_SQL, classify, INSTALL_DAYS, type TrafficFacts } from '../../src/telemetry/classes';
import { tick } from '../../src/telemetry/cron';
import { type Batch, customerBatch, eventOf, hexId, release, seconds, tokenFor, upload } from './helpers';

const DAY = 86400;
const db = () => env.TELEMETRY_DB;
const one = (sql: string, ...binds: unknown[]) => db().prepare(sql).bind(...binds).first<Record<string, any>>();
const all = async (sql: string, ...binds: unknown[]) => (await db().prepare(sql).bind(...binds).all<Record<string, any>>()).results;

async function send(batch: Batch) {
  const response = await upload(batch, await tokenFor(batch.client.install_id as string));
  expect(response.status).toBe(202);
  expect(await response.json()).toMatchObject({ rejected: 0, unknown: 0 });
}

async function fold(now = seconds() + DAY) {
  for (let i = 0; i < 6; i += 1) {
    const result = await tick(env, now);
    expect(result.error).toBeUndefined();
    if (result.step === 'fold' && result.outcome === 'done') return;
  }
  throw new Error('fold did not finish');
}

const window = () => new Date(seconds() * 1000).toISOString().slice(0, 13);
const counter = (type: string, rows: { k?: string; d: Record<string, unknown>; n: number }[]) => ({
  type,
  window: window(),
  rows: rows.map((row) => ({ k: 'n', ...row })),
});
const run = (props: Record<string, unknown>) => ({ type: 'feature.run', window: window(), props });
const classOf = async (id: string) =>
  (await one(`SELECT ${CLASS_SQL} AS class FROM ${INSTALL_DAYS} WHERE f.install_id = ?`, id))?.class;

beforeEach(() => release('0.0.25', '0.0.70'));

describe('day facts', () => {
  it('counts uses, runs with their outcomes and friction in one row per feature and driver', async () => {
    const id = hexId('f1');
    const batch = customerBatch(id);
    batch.events = [
      eventOf(batch, 'session.summary'),
      counter('feature.use', [
        { d: { feature: 'gating.gate.adjust', driver: 'ui' }, n: 5 },
        { d: { feature: 'gating.gate.adjust', driver: 'agent' }, n: 2 },
        { d: { feature: 'gating.gate.commit', driver: 'ui' }, n: 1 },
      ]),
      run({ feature: 'gating.auto.run', driver: 'ui', outcome: 'ok', duration: '2-10s' }),
      run({ feature: 'gating.auto.run', driver: 'ui', outcome: 'failed', duration: '<0.1s', repeat: true }),
      run({ feature: 'gating.auto.run', driver: 'ui', outcome: 'refused' }),
      counter('feature.friction', [
        { d: { feature: 'gating.gate.adjust', kind: 'undo' }, n: 3 },
        // The run says it was a repeat; the tab's own count of it is not a second one.
        { d: { feature: 'gating.auto.run', kind: 'repeat' }, n: 4 },
        { d: { feature: 'notebook.step.run', kind: 'lock_shown' }, n: 2 },
      ]),
      counter('app.activity', [{ k: 'active_minutes', d: {}, n: 7 }, { k: 'active_minutes', d: {}, n: 6 }]),
    ];
    await send(batch);
    await fold();

    const rows = await all('SELECT * FROM fact_feature_day WHERE install_id = ? ORDER BY feature, driver', id);
    expect(rows.map((r) => [r.feature, r.driver, r.n])).toEqual([
      ['gating.auto.run', 'ui', 3],
      ['gating.gate.adjust', 'agent', 2],
      ['gating.gate.adjust', 'ui', 5],
      ['gating.gate.commit', 'ui', 1],
      ['notebook.step.run', 'ui', 0],
    ]);
    expect(rows[0]).toMatchObject({ ok: 1, failed: 1, refused: 1, cancelled: 0, abandoned: 0, repeats: 1, b0: 1, b3: 1, b8: 0 });
    expect(rows[2]).toMatchObject({ undo: 3, ok: 0 });
    expect(rows[4]).toMatchObject({ lock_shown: 2 });
    expect(await all('SELECT kind, n FROM fact_friction_day WHERE install_id = ? ORDER BY kind', id)).toEqual([
      { kind: 'lock_shown', n: 2 },
      { kind: 'repeat', n: 4 },
      { kind: 'undo', n: 3 },
    ]);
    expect(await one('SELECT * FROM fact_install_day WHERE install_id = ?', id)).toMatchObject({
      sessions: 1, active_minutes: 13, run_class: 'interactive', internal: 0, license_tier: 'pro', crashed: 1, errors: 0,
    });
  });

  it('maps an old client by the legacy names, and tells a sample dataset from the person’s own', async () => {
    const id = hexId('f2');
    const batch = customerBatch(id, { plexora_version: '0.0.70', mode: 'diagnostics' });
    delete batch.client.run_class;
    delete batch.client.internal;
    const sample = eventOf(batch, 'dataset.opened');
    const own = structuredClone(sample);
    const { platform: _p, format: _f, sample_data: _s, ...older } = own.props as Record<string, unknown>;
    own.props = { ...older, bundle_formats: ['xenium'], image_kind: 'ome_tiff' };
    batch.events = [counter('feature.summary', [{ d: { plugin: 'gating', feature: 'gate.commit' }, n: 4 }]), sample, own];
    await send(batch);
    await fold();
    expect(await one('SELECT * FROM fact_feature_day WHERE install_id = ?', id)).toMatchObject({
      feature: 'gating.gate.commit', driver: 'ui', n: 4, ok: 0, b0: 0,
    });
    expect(await one('SELECT * FROM fact_install_day WHERE install_id = ?', id)).toMatchObject({
      datasets_opened: 2, own_datasets: 1, run_class: null, qualifying_actions: 4,
    });
    expect((await all('SELECT platform, format, sample_data, n FROM fact_dataset_day WHERE install_id = ? ORDER BY sample_data', id))).toEqual([
      { platform: 'xenium', format: 'ome_tiff', sample_data: null, n: 1 },
      { platform: 'visium', format: 'tiff', sample_data: 1, n: 1 },
    ]);
    // A client that cannot say how it is run is taken for a person's.
    expect(await classOf(id)).toBe('customer');
  });

  it('keeps flows, failed imports, decisions and the first day of a milestone', async () => {
    const id = hexId('f3');
    await send(customerBatch(id));
    await send(customerBatch(id));
    await fold();
    expect(await one('SELECT * FROM fact_flow_day WHERE install_id = ?', id)).toMatchObject({ flow: 'gating_session', from_step: 'inspect', to_step: 'inspect', n: 24 });
    expect(await one(`SELECT * FROM fact_dataset_day WHERE install_id = ? AND shape_key LIKE 'import:%'`, id)).toMatchObject({
      shape_key: 'import:corrupt:tiff:visium', n: 2,
    });
    const decisions = await all('SELECT * FROM fact_decision WHERE install_id = ?', id);
    expect(decisions).toHaveLength(2);
    expect(decisions[0]).toMatchObject({ algorithm: 'gating.auto', outcome: 'adjusted', subject: 'm:cd3', shift: '<1', saturated: 1 });
    expect(await one('SELECT * FROM fact_error_day WHERE install_id = ?', id)).toMatchObject({ fp: '0123456789abcdef', n: 24 });
    const today = dayOf(seconds());
    expect(await one('SELECT * FROM install_milestones WHERE install_id = ?', id)).toMatchObject({ milestone: 'first_licensed_launch', first_day: today });
  });

  it('one interactive session makes the day a person’s, and an internal mark holds for every day', async () => {
    const mixed = hexId('f4');
    await send(customerBatch(mixed, { run_class: 'ci' }));
    await send(customerBatch(mixed));
    await send(customerBatch(mixed, { run_class: 'automation' }));
    const staff = hexId('f5');
    await send(customerBatch(staff));
    await fold();
    expect(await one('SELECT run_class FROM fact_install_day WHERE install_id = ?', mixed)).toMatchObject({ run_class: 'interactive' });
    expect(await classOf(staff)).toBe('customer');
    // The machine says so only later: the day already folded is corrected as it is read.
    await db().prepare('UPDATE install_traffic SET internal = 1 WHERE install_id = ?').bind(staff).run();
    expect(await classOf(staff)).toBe('internal');
  });

  it('ephemeral is one day with no dataset and no input; a second day ends it', async () => {
    const quiet = (id: string) => {
      const batch = customerBatch(id);
      batch.events = [eventOf(batch, 'session.summary')];
      return batch;
    };
    const id = hexId('f6');
    await send(quiet(id));
    await fold();
    expect(await classOf(id)).toBe('ephemeral');
    // The same install seen on the day before as well: folded, the second day counts.
    await db().prepare(
      `INSERT INTO batches SELECT ?2, install_id, 'ffffffffffffffffffffffffffffffff', received + 86400, session_id, version, python, os, arch, launch_mode,
         deployment, scheduler, install_kind, mode, country, events, errors, bytes, priority_max, has_session, events_json, events_gz
       FROM batches WHERE install_id = ?1`,
    ).bind(id, addDays(dayOf(seconds()), 1)).run();
    for (let i = 0; i < 12; i += 1) await tick(env, seconds() + 2 * DAY);
    expect(await one('SELECT days_active FROM installs WHERE install_id = ?', id)).toMatchObject({ days_active: 2 });
    expect((await all(`SELECT ${CLASS_SQL} AS class FROM ${INSTALL_DAYS} WHERE f.install_id = ?`, id)).map((r) => r.class)).toEqual(['customer', 'customer']);
  });

  it('stays inside the 50 statements a free-plan invocation may run', async () => {
    await send(customerBatch(hexId('f7')));
    await db().prepare('INSERT INTO replay_queue VALUES (?1, 0)').bind(dayOf(seconds())).run();
    let statements = 0;
    const counting = new Proxy(env.TELEMETRY_DB, {
      get(target, prop) {
        if (prop === 'prepare') return (sql: string) => { statements += 1; return target.prepare(sql); };
        const value = Reflect.get(target, prop);
        return typeof value === 'function' ? value.bind(target) : value;
      },
    });
    for (let i = 0; i < 14; i += 1) {
      statements = 0;
      const result = await tick({ ...env, TELEMETRY_DB: counting as D1Database }, seconds() + DAY);
      expect(statements, String(result.step)).toBeLessThanOrEqual(50);
    }
  });
});

describe('the traffic class', () => {
  const base: TrafficFacts = { version: '0.0.70', install_kind: 'desktop', run_class: 'interactive', internal: false, ephemeral: false };
  const table: [string, Partial<TrafficFacts>, string][] = [
    ['a released build in use', {}, 'customer'],
    ['a client from before run_class', { run_class: null }, 'customer'],
    ['a pip install of a release', { install_kind: 'pip' }, 'customer'],
    ['the website', { install_kind: 'web' }, 'customer'],
    ['nothing opened, one day', { ephemeral: true }, 'ephemeral'],
    ['a script', { run_class: 'automation' }, 'automation'],
    ['a CI job', { run_class: 'ci' }, 'automation'],
    ['a script seen once', { run_class: 'automation', ephemeral: true }, 'automation'],
    ['a source checkout of a released version', { install_kind: 'editable' }, 'development'],
    ['a .dev build', { version: '0.0.70.dev3' }, 'development'],
    ['a local build', { version: '0.0.70+local' }, 'development'],
    ['a version never released', { version: '9.9.9' }, 'development'],
    ['no version', { version: null }, 'development'],
    ['a developer’s script', { install_kind: 'editable', run_class: 'ci', ephemeral: true }, 'development'],
    ['a BioCognia machine', { internal: true }, 'internal'],
    ['a BioCognia checkout in CI', { internal: true, install_kind: 'editable', run_class: 'ci' }, 'internal'],
  ];

  it('is the same rule in TypeScript and in SQL', async () => {
    const releases = new Set(['0.0.70']);
    for (const [label, change, expected] of table) {
      const facts = { ...base, ...change };
      expect(classify(facts, releases), label).toBe(expected);
      const id = hexId('c');
      await db().prepare(
        `INSERT INTO fact_install_day (day, install_id, version, install_kind, run_class, internal, sessions, batches, events, active_minutes,
           datasets_opened, own_datasets, qualifying_actions, workflows_completed, errors, crashed)
         VALUES ('2026-01-01', ?1, ?2, ?3, ?4, ?5, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0)`,
      ).bind(id, facts.version, facts.install_kind, facts.run_class, Number(facts.internal)).run();
      await db().prepare('INSERT INTO install_traffic (install_id, ephemeral, updated_day) VALUES (?1, ?2, ?3)').bind(id, Number(facts.ephemeral), '2026-01-01').run();
      expect(await classOf(id), `${label} (SQL)`).toBe(expected);
    }
    expect(buildClass({ version: '0.0.70', install_kind: null }, releases)).toBe('released');
  });
});
