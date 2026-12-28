/** GET /v1/telemetry/config and the consent hint. */
import { env } from 'cloudflare:test';
import { beforeEach, describe, expect, it } from 'vitest';

import type { Env } from '../../src/env';
import worker from '../../src/index';
import { consentRequired } from '../../src/telemetry/consent';
import { forceStop } from '../../src/telemetry/budget';
import { resetLimits } from '../../src/telemetry/limiter';
import { adminPost, BASE, count, customerBatch, hexId, seconds, tokenFor, upload } from './helpers';

const ctx = { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext;

function ask(country: string | null, overrides: Partial<Env> = {}, headers: Record<string, string> = {}) {
  const request = new Request(`${BASE}/v1/telemetry/config`, { headers, ...(country ? { cf: { country } as never } : {}) }) as unknown as Request<unknown, CfProperties>;
  return worker.fetch(request, { ...env, ...overrides } as Env, ctx);
}
const config = async (response: Response) => ((await response.json()) as { config: Record<string, unknown> }).config;

beforeEach(() => resetLimits());

describe('consent_required', () => {
  it('is true in the EU, the EEA, the UK and Switzerland, and where the country is not known', () => {
    const eu = 'AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE'.split(' ');
    expect(eu).toHaveLength(27);
    for (const country of [...eu, 'IS', 'LI', 'NO', 'GB', 'CH', 'RE', null, undefined, '', 'XX', 'T1']) expect(consentRequired(country), String(country)).toBe(true);
    for (const country of ['US', 'CA', 'JP', 'AU', 'IN', 'BR', 'UA', 'RS', 'TR']) expect(consentRequired(country), country).toBe(false);
  });

  it('comes with every reply', async () => {
    const id = hexId('cc');
    const uploaded = (await (await upload(customerBatch(id), await tokenFor(id))).json()) as { config: object };
    expect(uploaded.config).toMatchObject({ consent_required: true, level_max: 'standard' });
    expect(await config(await ask('US'))).toMatchObject({ consent_required: false });
    expect(await config(await ask('DE'))).toMatchObject({ consent_required: true });
  });
});

describe('GET /config', () => {
  it('answers without a token, and stores nothing', async () => {
    const response = await ask('US');
    expect(response.status).toBe(200);
    expect(response.headers.get('Cache-Control')).toBe('no-store');
    expect(await response.json()).toEqual({
      schema: 1,
      config: { level_max: 'standard', upload_interval_s: 3600, sample: 1, disabled_until: 0, consent_required: false },
    });
    for (const table of ['register_quota', 'installs', 'batches', 'budget_daily']) expect(await count(table), table).toBe(0);
  });

  it('carries the ceiling and the pause set for every version', async () => {
    await adminPost('/admin/api/client-config', { version: '*', level_max: 'diagnostics', disabled: true });
    const got = await config(await ask('US'));
    expect(got.level_max).toBe('diagnostics');
    expect(got.disabled_until).toBeGreaterThan(seconds());
    expect((await adminPost('/admin/api/client-config', { version: '*', level_max: 'standard' })).status).toBe(200);
    expect((await adminPost('/admin/api/client-config', { version: '*', level_max: 'everything' })).status).toBe(400);
    expect(await config(await ask('US'))).toMatchObject({ level_max: 'standard', disabled_until: 0 });
  });

  it('still answers when the budget has stopped, with the pause', async () => {
    forceStop(seconds());
    const response = await ask('US');
    expect(response.status).toBe(200);
    expect((await config(response)).disabled_until).toBeGreaterThan(seconds());
  });

  it('is limited per address', async () => {
    const at = (ip: string) => ask('US', { CONFIG_LIMIT_PER_HOUR: '2' }, { 'CF-Connecting-IP': ip });
    expect([(await at('203.0.113.1')).status, (await at('203.0.113.1')).status]).toEqual([200, 200]);
    const refused = await at('203.0.113.1');
    expect(refused.status).toBe(429);
    expect(Number(refused.headers.get('Retry-After'))).toBeGreaterThan(0);
    expect((await at('203.0.113.2')).status).toBe(200);
  });

  it('admits the website', async () => {
    const response = await ask('US', {}, { Origin: 'https://viewer.plexoraapp.com' });
    expect(response.headers.get('Access-Control-Allow-Origin')).toBe('https://viewer.plexoraapp.com');
    expect((await ask('US', {}, { Origin: 'https://example.com' })).headers.get('Access-Control-Allow-Origin')).toBeNull();
  });
});
