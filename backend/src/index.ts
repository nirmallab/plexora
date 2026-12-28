/**
 * Plexora telemetry Worker: one host serving /v1/telemetry/*, /healthz and
 * /admin/*, /internal/* for the BioCognia platform (its secret or a 404), plus
 * the quarter-hourly maintenance cron.
 */
import { Hono } from 'hono';

import { admin } from './admin/routes';
import type { Env } from './env';
import { nowSeconds } from './env';
import { type AppEnv, NO_STORE } from './http';
import { internal } from './internal/routes';
import { addPending, cachedState } from './telemetry/budget';
import { scheduled } from './telemetry/cron';
import { telemetry } from './telemetry/ingest';
import { SCHEMA_VERSION, VECTORS_FINGERPRINT } from './telemetry/schema';

const app = new Hono<AppEnv>();

// Every request counts against the Worker request share. Counted in isolate
// memory and added to the next budget_daily upsert, so a request that writes
// nothing (a 401, /healthz) costs no D1 write to meter.
app.use('*', async (_c, next) => {
  addPending('requests');
  await next();
});

// /v1 answers Plexora processes (no Origin) and Plexora's website, whose
// Python sends from the page: exact-origin CORS on each route (cors.ts).
app.route('/v1/telemetry', telemetry);

/**
 * Liveness, from the isolate cache only: never a D1 read. `vectors` names the
 * allowlist this deploy validates against, so a release can check that the
 * live Worker knows everything the client it ships can say
 * (scripts/release.py telemetry).
 */
app.get('/healthz', (c) => {
  const now = nowSeconds();
  return c.json(
    { ok: true, ts: now, budget_state: cachedState(now), schema: SCHEMA_VERSION, vectors: VECTORS_FINGERPRINT },
    200,
    NO_STORE,
  );
});

app.route('/admin', admin);
app.route('/internal', internal);

app.notFound((c) => c.json({ error: 'Not found.' }, 404, NO_STORE));
app.onError((error, c) => {
  console.error('unhandled', error);
  return c.json({ error: 'Internal error.' }, 500, NO_STORE);
});

export default {
  fetch: app.fetch,
  scheduled,
} satisfies ExportedHandler<Env>;
