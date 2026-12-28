import type { Env } from '../../src/env';

declare module 'cloudflare:test' {
  interface ProvidedEnv extends Env {
    /** schema.sql, read node-side in vitest.workers.config.ts. */
    TEST_SCHEMA_SQL: string;
    /** oneoff/: the files run once by hand at the 2026-12-26 migration. */
    TEST_BACKFILL_SQL: string;
    TEST_DROP_SQL: string;
  }
}
