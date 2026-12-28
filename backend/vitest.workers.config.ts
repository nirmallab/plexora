import { readFileSync } from 'node:fs';

import { defineWorkersConfig } from '@cloudflare/vitest-pool-workers/config';

/**
 * Route tests: the real Worker in workerd against local D1 and R2, driven
 * through `SELF.fetch` and the exported `scheduled` handler. schema.sql is read
 * node-side and handed in as a binding, because nothing in a Worker can read
 * from disk; applying the real file is what makes a schema change break tests.
 */
const schema = readFileSync(new URL('./schema.sql', import.meta.url), 'utf8');
const oneoff = (name: string) => readFileSync(new URL(`./oneoff/${name}`, import.meta.url), 'utf8');

export default defineWorkersConfig({
  esbuild: { jsx: 'automatic', jsxImportSource: 'hono/jsx' },
  test: {
    name: 'workers',
    // A test here is many requests and cron ticks; the default 5 s fails on a busy machine.
    testTimeout: 30_000,
    include: ['test/routes/**/*.test.ts'],
    setupFiles: ['./test/routes/setup.ts'],
    poolOptions: {
      workers: {
        wrangler: { configPath: './wrangler.toml' },
        miniflare: {
          bindings: {
            TEST_SCHEMA_SQL: schema,
            TEST_BACKFILL_SQL: oneoff('2026-12-26-honest-counts.sql'),
            TEST_DROP_SQL: oneoff('2026-12-26-drop-replaced-rollups.sql'),
            TELEMETRY_HMAC_KEY: 'test-hmac-current',
            IP_HASH_KEY: 'test-ip-pepper',
            ADMIN_TOKEN: 'test-admin',
            INTERNAL_SECRET: 'test-internal',
            MARKERS_HMAC_KEY: 'test-markers',
            // http, so the cookie helpers drop `Secure` and the tests can
            // follow the sign-in flow the way `wrangler dev` would.
            PUBLIC_BASE_URL: 'http://localhost',
          },
        },
      },
    },
  },
});
