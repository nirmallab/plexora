/** No console count includes a class it was not asked for. */
import { env } from 'cloudflare:test';
import { describe, expect, it } from 'vitest';

import { dayOf } from '../../src/env';
import { Meter } from '../../src/telemetry/budget';
import { tick } from '../../src/telemetry/cron';
import * as q from '../../src/telemetry/queries';
import { admin, customerBatch, eventOf, hexId, release, seconds, tokenFor, upload } from './helpers';

const DAY = 86400;
const today = dayOf(seconds());

/** One install of every class; only the first is a customer's. */
async function seed() {
  await release();
  const kinds: [string, Record<string, unknown>, boolean][] = [
    ['customer', {}, false],
    ['ephemeral', {}, true],
    ['internal', { internal: true }, false],
    ['development', { install_kind: 'editable' }, false],
    ['automation', { run_class: 'ci' }, false],
  ];
  const ids: Record<string, string> = {};
  for (const [name, client, quiet] of kinds) {
    const id = hexId('5c');
    ids[name] = id;
    const batch = customerBatch(id, client);
    if (quiet) batch.events = [eventOf(batch, 'session.summary')];
    expect((await upload(batch, await tokenFor(id))).status).toBe(202);
  }
  for (let i = 0; i < 12; i += 1) await tick(env, seconds() + DAY);
  return ids;
}

const json = async (path: string) => (await (await admin(path)).json()) as Record<string, any>;

describe('the console', () => {
  it('counts released builds in use, and each other class when asked', async () => {
    const ids = await seed();
    const usage = await json('/admin/usage');
    // The range ends on the last folded day, not on a today that has nothing yet.
    expect(usage.filters).toMatchObject({ to: today, class: 'customer' });
    expect(usage).toMatchObject({ dau: 1, wau: 1, mau: 1, installs: 1, new_installs: 1, returning: 0 });
    expect(usage.versions).toMatchObject([{ version: '0.0.25', installs: 1 }]);
    expect(usage.os[0].installs).toBe(1);
    expect(usage.classes.map((c: any) => [c.class, c.installs])).toEqual([['customer', 1], ['ephemeral', 1], ['internal', 1], ['development', 1], ['automation', 1]]);
    for (const name of Object.keys(ids)) expect((await json(`/admin/usage?class=${name}`)).installs, name).toBe(1);
    expect((await json('/admin/usage?class=all')).installs).toBe(5);
    expect((await json('/admin/usage?class=nonsense')).installs).toBe(1);

    // Every one of the four that opened something sent the same batch: one of them counts.
    const features = await json('/admin/features');
    expect(features.features.find((f: any) => f.feature === 'gating.gate.adjust')).toMatchObject({ n: 12, installs: 1 });
    expect(features.plugins[0].opens).toBe(12);
    expect((await json('/admin/features?class=all')).plugins[0].opens).toBe(48);
    expect((await json('/admin/data')).modalities[0]).toMatchObject({ n: 1, installs: 1 });
    expect((await json('/admin/performance')).metrics.find((m: any) => m.metric === 'render.summary.tile_ms').n).toBe(12);
    expect((await json('/admin/errors')).errors[0]).toMatchObject({ count: 12, installs: 1 });
    expect((await json('/admin/errors/0123456789abcdef')).installs).toBe(1);
    expect((await json('/admin/errors/0123456789abcdef?class=all')).installs).toBe(4);
    expect((await json(`/admin/installs/${ids.internal}`)).days[0].class).toBe('internal');
  });

  it('leaves out a machine staff marked as ours, past days too, and takes the mark back', async () => {
    const ids = await seed();
    const mark = (id: string, internal: unknown) => admin(`/admin/api/installs/${id}/internal`, { method: 'POST',
      headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ internal }) });
    const both = async () => [(await json('/admin/usage')).installs, (await json('/admin/usage?class=internal')).installs];
    expect(await both()).toEqual([1, 1]);
    expect((await mark(ids.customer!, true)).status).toBe(200);
    expect(await both()).toEqual([0, 2]);
    // A later night, and the same day folded again, keep the mark.
    await env.TELEMETRY_DB.prepare("UPDATE maintenance_state SET state = 'pending' WHERE step = 'facts'").run().catch(() => null);
    for (let i = 0; i < 12; i += 1) await tick(env, seconds() + 2 * DAY);
    expect(await json(`/admin/installs/${ids.customer}`)).toMatchObject({ marked: true, internal: false });
    expect(await both()).toEqual([0, 2]);
    const html = await (await admin(`/admin/installs/${ids.customer}`, { headers: { Accept: 'text/html' } })).text();
    expect(html).toContain('Count it as a user’s');
    expect((await mark(ids.customer!, false)).status).toBe(200);
    expect(await both()).toEqual([1, 1]);
    // What the machine says of itself is not staff's to take back.
    await mark(ids.internal!, false);
    expect(await both()).toEqual([1, 1]);
    expect((await mark(ids.customer!, 'yes')).status).toBe(400);
    expect((await mark('0'.repeat(32), true)).status).toBe(404);
    const found = await admin(`/admin/installs?id=${ids.customer!.toUpperCase()}`, { redirect: 'manual' });
    expect([found.status, found.headers.get('Location')]).toEqual([302, `/admin/installs/${ids.customer}`]);
    expect((await admin('/admin/installs?id=nonsense')).status).toBe(400);
  });

  it('names a version that is in use and not registered as a release', async () => {
    const id = hexId('5d');
    await upload(customerBatch(id, { plexora_version: '0.0.98' }), await tokenFor(id));
    for (let i = 0; i < 4; i += 1) await tick(env, seconds() + DAY);
    expect((await json('/admin/usage')).unregistered).toEqual([{ version: '0.0.98', installs: 1 }]);
    const html = await (await admin('/admin/usage', { headers: { Accept: 'text/html' } })).text();
    expect(html).toContain('0.0.98');
  });

  it('puts the class clause in every statement over a fact or rollup table', async () => {
    const seen: string[] = [];
    const recording = new Proxy(env.TELEMETRY_DB, {
      get(target, prop) {
        if (prop === 'prepare') return (sql: string) => { seen.push(sql); return target.prepare(sql); };
        const value = Reflect.get(target, prop);
        return typeof value === 'function' ? value.bind(target) : value;
      },
    }) as D1Database;
    const meter = new Meter(recording);
    await env.TELEMETRY_DB.prepare(`INSERT INTO error_fingerprints (fp, first_seen, last_seen) VALUES ('0123456789abcdef', ?1, ?1)`).bind(today).run();
    await env.TELEMETRY_DB.prepare(`INSERT INTO installs (install_id, first_seen, last_seen) VALUES (?1, 0, 0)`).bind('a'.repeat(32)).run();
    const filters = q.parseFilters({}, today);
    await q.usage(meter, filters);
    await q.data(meter, filters);
    await q.features(meter, filters);
    await q.performance(meter, filters, 'none');
    await q.errors(meter, filters);
    await q.errorDetail(meter, '0123456789abcdef', seconds());
    await q.budget(meter, env, seconds());
    await q.backups(meter);
    await q.install(meter, 'a'.repeat(32), seconds());
    const counting = seen.filter((sql) => /\b(fact|rollup)_[a-z_]+/.test(sql));
    expect(counting.length).toBeGreaterThan(20);
    for (const sql of counting) expect(sql).toMatch(/AND \(\?\d+ = 'all' OR /);
    // The tables these replaced are read by nothing.
    expect(seen.join('\n')).not.toMatch(/daily_installs|daily_usage|version_usage|feature_usage|plugin_usage/);
  });
});
