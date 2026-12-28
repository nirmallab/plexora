# Plexora telemetry backend

One Cloudflare Worker (Hono + TypeScript) with one D1 database and one R2
bucket. It serves `/v1/telemetry/*` (the Plexora client), `/healthz`,
`/admin/*` (an engineering console and its API) and `/internal/*` (the
BioCognia platform, behind a secret), and runs one quarter-hourly cron. It is not
part of the Python wheel and shares no code with SCIMAP Pro's backend.

## Architecture

```
client ──POST /v1/telemetry/register──▶ token (PLEXORAT1.<b64url payload>.<HMAC>)
client ──POST /v1/telemetry/events (gzip JSON)──▶ cleanBatch (vectors) ──▶ one db.batch():
        S1 batches row (events_json + events_gz)   S2 installs upsert (only with session.summary)
        S3 budget_daily upsert RETURNING ──▶ 202 {accepted, rejected, dropped, unknown, duplicate, rotate, config}
client ──GET /v1/telemetry/config──▶ the same config object, no token
client ──POST /v1/telemetry/markers──▶ names cleaned again, counted by an HMAC per install and key
docs   ──POST /v1/telemetry/site──▶ the documentation site's own totals (site_day): no id, one origin, a fixed list of names
cron */15 ─▶ one slice of one step: facts → fold → export → verify → purge_batches → purge_rollups
             → archive_sweep → finalize (+ r2_reconcile on Sundays, monthly_export/verify on the 1st);
             then, if nothing is due, one slice of the oldest day in replay_queue
```

- **The vectors are the allowlist.** `vectors/plexora-vectors.json` is
  generated from the Python client's `schema.py` (`scripts/sync_telemetry_vectors.py`;
  never hand-edit). `src/telemetry/schema.ts` is a generic interpreter of its
  type language (`enum, pattern, int, bool, hist, list, map, struct`). Nothing
  in the Worker names a field for validation. The vectors are compiled in at
  deploy time, so a Plexora release can know words a deployed Worker does
  not; the interpreter is built for that. The wire format decides *shape*
  and the vectors decide *vocabulary*:
  - a shape fault (wrong JSON type, unknown envelope or row key, bad count or
    histogram, unknown event type) rejects the counter row or the event it is
    in, counted in `rejected`;
    in the envelope or client block (not an object, no `install_id`) it
    rejects the batch or registration with 400;
  - a vocabulary fault (a field the vectors do not name, a value they do not
    allow) drops just that value, counted in `unknown`, and keeps the rest. A
    counter row with an unknown key or dim goes whole (dropping the dim
    would merge buckets), and so does a list item or map entry, so a plugin
    with an unknown id is dropped rather than kept as `{version}`.

  Nothing unknown is ever stored, whichever way it fails. A field
  above the effective level is stripped (`anonymous < diagnostics < standard`;
  the level is the lowest of client `mode`, `client_config` and budget state).
  What was refused is counted by client version in `ingest_refusals` (Budget page). `/healthz` reports `schema` and
  `vectors`, the fingerprint of the allowlist this deploy was built with
  (also in the Usage page's header); `unknown > 0` in a 202 means the
  Worker is behind the client and should be redeployed.
- **The website is a client too.** Plexora's website runs the same Python
  client in a worker beside its page and posts through the page's fetch, so
  `/v1/telemetry/{register,events,config}` answer CORS for exactly
  `https://viewer.plexoraapp.com` and `https://plexora-viewer-preview.pages.dev`
  (`src/cors.ts`, the rules of biocognia-platform's `packages/shared/src/cors.ts`;
  `TELEMETRY_WEB_ORIGINS` adds exact origins for staging, none in production).
  A preflight ends in the middleware, before any D1 read. Each browser is an
  install, so `REGISTER_LIMIT_PER_DAY` is 1000 per address. Its batches say
  `deployment: web` (and `runtime: web` in the archived client block); the
  fold splits every performance metric by `runtime` (web | desktop, read from
  `deployment`), which the Performance page offers as an axis.
- **Ingest writes ≤ 3 D1 rows** (2 without a session summary). Every table is
  `WITHOUT ROWID` and there are no secondary indexes, so each write is one
  row. Both are asserted in the tests.
- **Facts, then rollups.** The `facts` step (`facts.ts`) writes one row per
  install and day, and per feature, flow, dataset kind, decision, error and
  friction kind (`fact_*`, 25 months). The `fold` step (`rollup.ts`) writes the
  engineering rollups (`rollup_*_day`), which name no install. `feature.summary`
  from older clients goes through the catalogue's `legacy` map. A `day` is the
  UTC day a batch was *received*: the last hour of an evening can count on the
  day after.
- **Traffic classes** (`classes.ts`): `internal`, `development`, `automation`,
  `ephemeral` or `customer`, the first that fits. A version that is not in
  `releases` is development. Facts hold the evidence and are classed when read,
  so registering a release or finding an internal machine corrects the past;
  rollups carry the class as of their last fold. Every console count goes
  through one clause whose default is `customer`; a test runs each page and
  checks its statements.
- **Replay** (`replay.ts`). A day in `replay_queue` is folded again, from its
  rows in `batches` or, once they are purged, from its archive. It runs only when
  nothing else is due and the budget is below `reduce`, about three ticks a day
  of history. A day with neither rows nor an archive keeps its facts.
  `POST /admin/api/replay {from, to}` queues days.
- **Consent.** `config.consent_required` is true for the EU and EEA, the UK and
  Switzerland by Cloudflare's country, and where the country is unknown.
- **Marker names** (`markers.ts`). No install id is stored: a reporter is an
  HMAC over the install id and the marker's key, so rows of different keys cannot
  be joined. `blocked` keys drop everything but the key.
- **Internal API** (`src/internal/routes.ts`). bioc-core calls it through its
  own service binding (`TELEMETRY`, declared in bioc-core's wrangler.toml; this
  Worker declares nothing for it) with `X-Internal-Secret`. Without the secret,
  every path is the same 404 as one that does not exist.
- **The folds are SQL.** Each runs `INSERT … SELECT … FROM batches,
  json_each(events_json) … ON CONFLICT DO UPDATE SET col = col + excluded.col`.
  The first slice of a day clears what the step fills (idempotent re-folds). Slices
  partition by install, so `COUNT(DISTINCT install_id)` adds up correctly.
  The slice and its cursor commit in one `db.batch()`.
- **Archives.** Each batch row carries its JSONL line as one gzip member
  (`events_gz`, stored as base64 TEXT because D1 returns BLOBs as number
  arrays). A daily archive is a byte concatenation of those members: a
  multi-member gzip, which `zcat`, Python's `gzip` and node's `zlib` read as
  one stream. Verify HEADs every part (size + `customMetadata.sha256`).
  `purge_batches` deletes a day only when its archive is verified, its facts and fold
  are done and it is not in `replay_queue`. The one exception is R2 at HARD past 45 days, which is logged as a
  `failed` `purge_unverified` row.
- **Admin.** Access JWT (RS256, verified against the team certs) → `Bearer
  ADMIN_TOKEN` (constant-time) → a stateless HMAC cookie (`HttpOnly;
  SameSite=Lax; Path=/admin`, `Secure` on https). The token sign-in
  (`POST /admin/login`) takes 10 attempts an hour per address and 30 in all
  (`src/admin/limit.ts`; counters in `register_quota`). Every page is HTML or JSON by
  `Accept`. Mutations need JSON and same-origin `Sec-Fetch-Site`/`Origin`. The
  CSP is `default-src 'none'`, with the one inline script and stylesheet pinned
  by hash. Charts are inline SVG and nothing loads from outside.

## Budget

The account's free tier is shared with SCIMAP Pro, so every limit is a
configurable **share** in `[vars]`: 40k requests, 40k D1 writes and 2M D1 reads
per day. The ratio is `max(requests, writes, reads)` over the shares.

| ratio | state | ingest | config reply | cron |
|---|---|---|---|---|
| < 0.5 | ok | normal | base | all |
| ≥ 0.5 | warn | normal | base | all |
| ≥ 0.7 | aggregate | normal | interval ×3, sample ≤ 0.5 | all |
| ≥ 0.85 | reduce | drop priority ≥ 6, strip what is above anonymous | anonymous, ×3, ≤ 0.25 | facts, fold, export/verify, purges |
| ≥ 0.95 | critical | keep priority ≤ 3 | anonymous, ×6 | export/verify, purges |
| ≥ 1.0 | stop | 503 + Retry-After to midnight, body unread | disabled_until midnight | tick reads and returns |

Ingest spends no read on this. It refreshes a per-isolate cache from the
`RETURNING` row of its own budget upsert. Requests that write nothing are
counted in memory and ride on the next upsert. A D1 error matching
`/limit|exceed|quota/` forces `stop` for the rest of the UTC day. `/healthz`
reports the cached state and never touches D1. The first ceiling reached is
always D1 writes (see plan B.9). The escape hatch is Workers Paid: raise the
shares and slice knobs, and nothing else changes.

Every response to the client that is a 2xx, 429 or 503 carries `config`
with exactly `level_max, upload_interval_s, sample, disabled_until,
consent_required`; so does `GET /v1/telemetry/config`. `/markers` waits (503)
from `reduce` on.

## Runbook (the owner runs this; deployed at https://analytics.plexoraapp.com)

### Deploying

Nobody needs to remember to. The Worker is deployed:

- by `scripts/release.py` before anything is built for a new version:
  `bump`, `all --release` and `ci` each compare this checkout's vectors
  fingerprint with the live `/healthz` and deploy `backend/` (typecheck,
  tests, `wrangler deploy`, then wait until `/healthz` reports the new
  fingerprint) when they differ. A dev build (`all --dev`) only warns;
- by `.github/workflows/backend.yml` on every push to `main` that changes
  `backend/`, once the two GitHub secrets below exist.

By hand, from a machine that has run `npx wrangler login`:

```bash
python scripts/release.py telemetry           # deploy if the live Worker is behind
python scripts/release.py telemetry --check   # only say; exit 1 if it is behind
python scripts/release.py telemetry --deploy  # deploy anyway (a Worker-only change)
```

### One-time setup

1. **Each release machine:** `cd backend && npm ci && npx wrangler login`.
   `python scripts/release.py doctor` shows `wrangler login` with the account,
   or `NOT logged in`.
2. **CI (optional, for the push-to-main deploy):** an API token from the
   Cloudflare dashboard's "Edit Cloudflare Workers" template, plus
   *Account · D1 · Edit*, scoped to this account and the `plexoraapp.com` zone;
   then `gh secret set CLOUDFLARE_API_TOKEN` and
   `gh secret set CLOUDFLARE_ACCOUNT_ID` (the account id from
   `npx wrangler whoami`). Until they exist the deploy job logs a notice and
   does nothing.

### Initial setup (once per Cloudflare account)

```bash
cd backend && npm i
npx wrangler d1 create plexora-telemetry            # paste database_id into wrangler.toml
npx wrangler r2 bucket create plexora-telemetry-archives
npm run db:init                                     # schema.sql → remote D1
npx wrangler secret put TELEMETRY_HMAC_KEY          # openssl rand -base64 32
npx wrangler secret put IP_HASH_KEY
npx wrangler secret put ADMIN_TOKEN
npx wrangler secret put INTERNAL_SECRET             # the same value as bioc-core's; unset, /internal/* is 404
npx wrangler secret put MARKERS_HMAC_KEY            # unset, /v1/telemetry/markers is 503; never rotate it
# optional: ACCESS_TEAM_DOMAIN / ACCESS_AUD in [vars], ADMIN_COOKIE_KEY secret, routes = [...]
npx wrangler deploy
curl -s https://<telemetry host>/healthz
```

`ENVIRONMENT = "production"` in `[vars]`: with `TELEMETRY_HMAC_KEY` or
`IP_HASH_KEY` unset, registration answers 503, no token verifies and the token
sign-in is refused. Only a non-production Worker (`.dev.vars`) falls back to
the development stand-ins in `src/env.ts`. A second registration of an install
id moves its `last_seen` only; the description changes through its uploads.

### Migrating

`schema.sql` is safe to run again: it only creates what is missing, and a table
that changes shape gets a new name. Files in `oneoff/` are run by hand, once, in
the order below. A deploy (`release.py`, or a push to `main`) does **not** run
any of them: a Worker deployed ahead of its schema goes on taking uploads, but
its cron stops at the first missing table until the schema is there.

For 2026-12-26 (facts, classes, markers), all of 1 to 4 on one UTC day, so that
no day falls between the queue and the new cron:

```bash
cd backend
npm run db:init                                                              # 1. the new tables
npx wrangler d1 execute plexora-telemetry --remote --file=oneoff/2026-12-26-honest-counts.sql   # 2. releases; past days queued
npx wrangler secret put INTERNAL_SECRET && npx wrangler secret put MARKERS_HMAC_KEY             # 3.
python ../scripts/release.py telemetry --deploy                              # 4.
# 5. wait until the Budget page shows no days waiting to be folded again (about 45 minutes a day of history), then
npx wrangler d1 execute plexora-telemetry --remote --file=oneoff/2026-12-26-drop-replaced-rollups.sql
```

The Worker before this one keeps working between 1 and 4. Rolling back to it is
possible until 5; it fills its own tables again from the next night.

### Registering a release

A version's users count as development until the version is registered. After
publishing one:

```bash
curl -X POST https://analytics.plexoraapp.com/admin/api/releases \
  -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"version": "0.0.76"}'
```

The Usage page names any version it sees that looks released and is not
registered.

To rotate the HMAC key, move the old value to `TELEMETRY_HMAC_KEY_PREVIOUS`
and set a new `TELEMETRY_HMAC_KEY`. Old tokens keep working and get
`rotate: true`, so clients re-register.

Local loop: `cp .dev.vars.example .dev.vars`, `npm run db:init:local`,
`npx wrangler dev`, then run Plexora with
`PLEXORA_TELEMETRY_ENDPOINT=http://127.0.0.1:8787`. To trigger a tick, use
`npx wrangler dev --test-scheduled` and
`curl "http://127.0.0.1:8787/__scheduled?cron=*/15+*+*+*+*"`, or
`POST /admin/api/maintenance/run`.

## Tests

`npm test` runs both projects. The node project (`test/*.test.ts`) covers the
vectors, the fixture contract, the interpreter, tokens and percentiles. The
workers project (`test/routes/*.test.ts`) applies `schema.sql` in workerd and
covers ingest, budget, facts, classes, fold, replay, archive, retention, cron,
markers, the internal API, admin and auth.
`npm run typecheck` runs `tsc --noEmit`.
`test/fixtures/sample-batch.json` is generated by the Python client and must
clean with `rejected == 0` and `unknown == 0`; it is the cross-language
contract.
