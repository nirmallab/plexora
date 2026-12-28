-- Plexora telemetry D1 schema.
--
-- Two rules hold for every table, and a test enforces both:
--   * WITHOUT ROWID, with a day-first or id primary key, so the key *is* the
--     storage order and range scans on it are the only access path needed;
--   * no secondary indexes. D1 bills one written row per index touched by a
--     write, and the free-tier ceiling that binds first is rows written.
-- The only queries that cannot range on a leading key are admin-only and are
-- bounded to a window in SQL.
--
-- Safe to re-run: every statement is IF NOT EXISTS, so running this file again
-- is also how an existing database gets the tables added since (README.md,
-- "Migrating"). A table therefore never changes shape here: a new shape is a
-- new table, and the old one is dropped by a file in oneoff/.

-- One row per installation. Identity columns are nulled (erased_at set) after
-- INSTALL_INACTIVE_ERASE_DAYS of silence or on an admin erase.
CREATE TABLE IF NOT EXISTS installs (
  install_id      TEXT PRIMARY KEY,
  first_seen      INTEGER NOT NULL,
  last_seen       INTEGER NOT NULL,
  last_active_day TEXT,
  version         TEXT,
  python          TEXT,
  os              TEXT,
  arch            TEXT,
  launch_mode     TEXT,
  deployment      TEXT,
  scheduler       TEXT,
  install_kind    TEXT,
  mode            TEXT,
  country         TEXT,
  days_active     INTEGER NOT NULL DEFAULT 0,
  erased_at       INTEGER,
  -- Reserved for a future licensing channel; always NULL in v1.
  machine_id_hash TEXT,
  license_id      TEXT,
  license_tier    TEXT
) WITHOUT ROWID;

-- One row per accepted upload. events_json feeds the json_each folds (SQLite
-- does the work, not Worker CPU); events_gz is the same JSONL line as one gzip
-- member, so the daily archive is a byte concatenation with no compression in
-- the cron. events_gz is base64 TEXT, not a BLOB: D1 hands BLOBs back as
-- arrays of numbers, and turning a 1 MiB export segment of those into bytes
-- would spend the cron's whole CPU budget; atob on text is native. PK order makes dedupe point lookups, rate limits PK range counts
-- and fold slices contiguous install ranges.
CREATE TABLE IF NOT EXISTS batches (
  day          TEXT NOT NULL,
  install_id   TEXT NOT NULL,
  id           TEXT NOT NULL,
  received     INTEGER NOT NULL,
  session_id   TEXT,
  version      TEXT,
  python       TEXT,
  os           TEXT,
  arch         TEXT,
  launch_mode  TEXT,
  deployment   TEXT,
  scheduler    TEXT,
  install_kind TEXT,
  mode         TEXT,
  country      TEXT,
  events       INTEGER NOT NULL,
  errors       INTEGER NOT NULL,
  bytes        INTEGER NOT NULL,
  priority_max INTEGER NOT NULL,
  has_session  INTEGER NOT NULL,
  events_json  TEXT NOT NULL,
  events_gz    TEXT NOT NULL,
  PRIMARY KEY (day, install_id, id)
) WITHOUT ROWID;

-- Written by the fold until 2026-12; fact_install_day replaced it. Read by
-- nothing, but it names installs, so erase and retention still cover it.
CREATE TABLE IF NOT EXISTS daily_installs (
  day         TEXT NOT NULL,
  install_id  TEXT NOT NULL,
  version     TEXT,
  launch_mode TEXT,
  deployment  TEXT,
  os          TEXT,
  country     TEXT,
  mode        TEXT,
  sessions    INTEGER NOT NULL,
  batches     INTEGER NOT NULL,
  events      INTEGER NOT NULL,
  errors      INTEGER NOT NULL,
  PRIMARY KEY (day, install_id)
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- Facts: one install, one day
--
-- Counts of installs and features come from these, so a range of days can be
-- asked for distinct installs. They hold evidence, not a verdict: the traffic
-- class is worked out when they are read (src/telemetry/classes.ts), so a
-- version registered as a release, or a machine found to be internal, corrects
-- history without a re-fold. Kept FACT_RETENTION_DAYS (25 months).
-- ---------------------------------------------------------------------------

-- Versions that were released. A build of any other version is development.
CREATE TABLE IF NOT EXISTS releases (
  version     TEXT PRIMARY KEY,
  released_at INTEGER NOT NULL
) WITHOUT ROWID;

-- What is known of an install across its days. `internal` only ever goes to 1
-- and `ephemeral` only ever to 0. An install with no row is ephemeral. `marked`
-- is staff's word that the machine is ours, set and taken back on its page.
CREATE TABLE IF NOT EXISTS install_traffic (
  install_id  TEXT PRIMARY KEY,
  run_class   TEXT,
  internal    INTEGER NOT NULL DEFAULT 0,
  marked      INTEGER NOT NULL DEFAULT 0,
  ephemeral   INTEGER NOT NULL DEFAULT 1,
  updated_day TEXT NOT NULL
) WITHOUT ROWID;

-- Description columns are the day's last upload's. run_class is NULL for
-- clients from before it was sent; own_datasets counts opens not marked as a
-- sample, which older clients could not say.
CREATE TABLE IF NOT EXISTS fact_install_day (
  day                 TEXT NOT NULL,
  install_id          TEXT NOT NULL,
  version             TEXT,
  install_kind        TEXT,
  launch_mode         TEXT,
  deployment          TEXT,
  os                  TEXT,
  country             TEXT,
  license_tier        TEXT,
  mode                TEXT,
  run_class           TEXT,
  internal            INTEGER NOT NULL,
  sessions            INTEGER NOT NULL,
  batches             INTEGER NOT NULL,
  events              INTEGER NOT NULL,
  active_minutes      INTEGER NOT NULL,
  datasets_opened     INTEGER NOT NULL,
  own_datasets        INTEGER NOT NULL,
  qualifying_actions  INTEGER NOT NULL,
  workflows_completed INTEGER NOT NULL,
  errors              INTEGER NOT NULL,
  crashed             INTEGER NOT NULL,
  PRIMARY KEY (day, install_id)
) WITHOUT ROWID;

-- ← feature.use, feature.run, feature.friction, and feature.summary through the
-- catalogue's legacy map. b0..b8 are run_labels bands. `n` counts uses and
-- runs, not friction. A run's outcomes add up to its n; an action has none.
CREATE TABLE IF NOT EXISTS fact_feature_day (
  day          TEXT NOT NULL,
  install_id   TEXT NOT NULL,
  feature      TEXT NOT NULL,
  driver       TEXT NOT NULL,
  tool         TEXT NOT NULL,
  n            INTEGER NOT NULL,
  ok           INTEGER NOT NULL,
  failed       INTEGER NOT NULL,
  cancelled    INTEGER NOT NULL,
  abandoned    INTEGER NOT NULL,
  refused      INTEGER NOT NULL,
  undo         INTEGER NOT NULL,
  repeats      INTEGER NOT NULL,
  lock_shown   INTEGER NOT NULL,
  lock_clicked INTEGER NOT NULL,
  errors_shown INTEGER NOT NULL,
  help         INTEGER NOT NULL,
  b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL,
  b3 INTEGER NOT NULL, b4 INTEGER NOT NULL, b5 INTEGER NOT NULL,
  b6 INTEGER NOT NULL, b7 INTEGER NOT NULL, b8 INTEGER NOT NULL,
  PRIMARY KEY (day, install_id, feature, driver, tool)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS fact_flow_day (
  day        TEXT NOT NULL,
  install_id TEXT NOT NULL,
  flow       TEXT NOT NULL,
  from_step  TEXT NOT NULL,
  to_step    TEXT NOT NULL,
  n          INTEGER NOT NULL,
  PRIMARY KEY (day, install_id, flow, from_step, to_step)
) WITHOUT ROWID;

-- One row per kind of dataset opened. A failed import is a row too, with
-- shape_key 'import:<failure>:<format>:<platform>'.
CREATE TABLE IF NOT EXISTS fact_dataset_day (
  day         TEXT NOT NULL,
  install_id  TEXT NOT NULL,
  shape_key   TEXT NOT NULL,
  modality    TEXT,
  platform    TEXT,
  format      TEXT,
  pixels      TEXT,
  channels    TEXT,
  cells       TEXT,
  samples     TEXT,
  is_3d       INTEGER,
  sample_data INTEGER,
  n           INTEGER NOT NULL,
  PRIMARY KEY (day, install_id, shape_key)
) WITHOUT ROWID;

-- ← algorithm.decision (standard level only). id is '<batch id>:<event index>',
-- so a re-fold writes the same rows.
CREATE TABLE IF NOT EXISTS fact_decision (
  day             TEXT NOT NULL,
  install_id      TEXT NOT NULL,
  id              TEXT NOT NULL,
  algorithm       TEXT NOT NULL,
  algo_version    TEXT,
  model_version   TEXT,
  kb_version      TEXT,
  subject         TEXT,
  outcome         TEXT NOT NULL,
  shift           TEXT,
  direction       TEXT,
  fraction_change TEXT,
  edits           TEXT,
  seconds         TEXT,
  confidence      TEXT,
  tier            TEXT,
  signal          TEXT,
  bimodality      TEXT,
  saturated       INTEGER,
  stain           TEXT,
  rank            TEXT,
  reason          TEXT,
  modality        TEXT,
  platform        TEXT,
  bit_depth       TEXT,
  channels        TEXT,
  cells           TEXT,
  is_3d           INTEGER,
  PRIMARY KEY (day, install_id, id)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS fact_error_day (
  day        TEXT NOT NULL,
  install_id TEXT NOT NULL,
  fp         TEXT NOT NULL,
  n          INTEGER NOT NULL,
  PRIMARY KEY (day, install_id, fp)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS fact_friction_day (
  day        TEXT NOT NULL,
  install_id TEXT NOT NULL,
  feature    TEXT NOT NULL,
  kind       TEXT NOT NULL,
  n          INTEGER NOT NULL,
  PRIMARY KEY (day, install_id, feature, kind)
) WITHOUT ROWID;

-- The first day each milestone was reported. Never cleared by a fold.
CREATE TABLE IF NOT EXISTS install_milestones (
  install_id TEXT NOT NULL,
  milestone  TEXT NOT NULL,
  first_day  TEXT NOT NULL,
  version    TEXT,
  PRIMARY KEY (install_id, milestone)
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- Engineering rollups: no install id. `class` is the traffic class as known
-- when the day was folded; a replay of the day brings it up to date.
-- ---------------------------------------------------------------------------

-- ← tool.summary (keys open/close/fold/activate/load_failed; load_ms bins).
CREATE TABLE IF NOT EXISTS rollup_tool_day (
  day         TEXT NOT NULL,
  version     TEXT NOT NULL,
  class       TEXT NOT NULL,
  plugin      TEXT NOT NULL,
  opens       INTEGER NOT NULL,
  closes      INTEGER NOT NULL,
  folds       INTEGER NOT NULL,
  activates   INTEGER NOT NULL,
  load_failed INTEGER NOT NULL,
  installs    INTEGER NOT NULL,
  b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL,
  b3 INTEGER NOT NULL, b4 INTEGER NOT NULL, b5 INTEGER NOT NULL,
  b6 INTEGER NOT NULL, b7 INTEGER NOT NULL, b8 INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, plugin)
) WITHOUT ROWID;

-- ← function.summary (source, fn; keys n/err/ms) + capability.summary n as agent.
CREATE TABLE IF NOT EXISTS rollup_function_day (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  class       TEXT NOT NULL,
  source   TEXT NOT NULL,
  fn       TEXT NOT NULL,
  n        INTEGER NOT NULL,
  err      INTEGER NOT NULL,
  installs INTEGER NOT NULL,
  b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL,
  b3 INTEGER NOT NULL, b4 INTEGER NOT NULL, b5 INTEGER NOT NULL,
  b6 INTEGER NOT NULL, b7 INTEGER NOT NULL, b8 INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, source, fn)
) WITHOUT ROWID;

-- ← capability.summary (n by outcome/transport; ms bins).
CREATE TABLE IF NOT EXISTS rollup_capability_day (
  day        TEXT NOT NULL,
  version    TEXT NOT NULL,
  class       TEXT NOT NULL,
  capability TEXT NOT NULL,
  owner      TEXT NOT NULL,
  ok         INTEGER NOT NULL,
  err        INTEGER NOT NULL,
  refused    INTEGER NOT NULL,
  nested     INTEGER NOT NULL,
  installs   INTEGER NOT NULL,
  b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL,
  b3 INTEGER NOT NULL, b4 INTEGER NOT NULL, b5 INTEGER NOT NULL,
  b6 INTEGER NOT NULL, b7 INTEGER NOT NULL, b8 INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, capability, owner)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS rollup_transition_day (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  class       TEXT NOT NULL,
  from_cap TEXT NOT NULL,
  to_cap   TEXT NOT NULL,
  n        INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, from_cap, to_cap)
) WITHOUT ROWID;

-- ← dataset.opened props.
CREATE TABLE IF NOT EXISTS rollup_modality_day (
  day         TEXT NOT NULL,
  version     TEXT NOT NULL,
  class       TEXT NOT NULL,
  modality    TEXT NOT NULL,
  image_kind  TEXT NOT NULL,
  run_format  TEXT NOT NULL,
  table_kind  TEXT NOT NULL,
  n           INTEGER NOT NULL,
  installs    INTEGER NOT NULL,
  distributed INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, modality, image_kind, run_format, table_kind)
) WITHOUT ROWID;

-- A new scale dimension is a new `dim` value, never a new column.
CREATE TABLE IF NOT EXISTS rollup_scale_day (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  class       TEXT NOT NULL,
  dim      TEXT NOT NULL,
  band     TEXT NOT NULL,
  n        INTEGER NOT NULL,
  installs INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, dim, band)
) WITHOUT ROWID;

-- metric = '<event>.<key>'; dims_key = canonical 'k=v;k=v' over a fixed
-- per-metric subset (<= 4) of validated dims, built in SQL.
CREATE TABLE IF NOT EXISTS rollup_perf_day (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  class       TEXT NOT NULL,
  metric   TEXT NOT NULL,
  dims_key TEXT NOT NULL,
  n        INTEGER NOT NULL,
  ok       INTEGER NOT NULL,
  err      INTEGER NOT NULL,
  sum      REAL,
  max      REAL,
  b0 INTEGER NOT NULL, b1 INTEGER NOT NULL, b2 INTEGER NOT NULL,
  b3 INTEGER NOT NULL, b4 INTEGER NOT NULL, b5 INTEGER NOT NULL,
  b6 INTEGER NOT NULL, b7 INTEGER NOT NULL, b8 INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, metric, dims_key)
) WITHOUT ROWID;

-- The registry: never cleared by a fold. Counts are summed from rollup_error_day at
-- read time so a re-fold cannot double them.
CREATE TABLE IF NOT EXISTS error_fingerprints (
  fp            TEXT PRIMARY KEY,
  side          TEXT,
  exception     TEXT,
  component     TEXT,
  route         TEXT,
  action        TEXT,
  file          TEXT,
  plugin        TEXT,
  first_seen    TEXT NOT NULL,
  last_seen     TEXT NOT NULL,
  first_version TEXT,
  last_version  TEXT,
  muted_at      INTEGER,
  muted_by      TEXT,
  notes         TEXT
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS rollup_error_day (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  class       TEXT NOT NULL,
  fp       TEXT NOT NULL,
  n        INTEGER NOT NULL,
  installs INTEGER NOT NULL,
  PRIMARY KEY (day, version, class, fp)
) WITHOUT ROWID;

-- Per-version server config; version '*' is the default for every version.
CREATE TABLE IF NOT EXISTS client_config (
  version           TEXT PRIMARY KEY,
  level_max         TEXT,
  upload_interval_s INTEGER,
  sample            REAL,
  disabled_until    INTEGER NOT NULL DEFAULT 0,
  note              TEXT,
  updated_at        INTEGER NOT NULL,
  updated_by        TEXT
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS register_quota (
  ip_hash TEXT NOT NULL,
  day     TEXT NOT NULL,
  n       INTEGER NOT NULL,
  PRIMARY KEY (ip_hash, day)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS budget_daily (
  day              TEXT PRIMARY KEY,
  requests         INTEGER NOT NULL DEFAULT 0,
  register_requests INTEGER NOT NULL DEFAULT 0,
  admin_requests   INTEGER NOT NULL DEFAULT 0,
  cron_ticks       INTEGER NOT NULL DEFAULT 0,
  batches          INTEGER NOT NULL DEFAULT 0,
  events           INTEGER NOT NULL DEFAULT 0,
  duplicates       INTEGER NOT NULL DEFAULT 0,
  rate_limited     INTEGER NOT NULL DEFAULT 0,
  refused_503      INTEGER NOT NULL DEFAULT 0,
  dropped_events   INTEGER NOT NULL DEFAULT 0,
  d1_rows_read     INTEGER NOT NULL DEFAULT 0,
  d1_rows_written  INTEGER NOT NULL DEFAULT 0,
  bytes_in         INTEGER NOT NULL DEFAULT 0,
  r2_puts          INTEGER NOT NULL DEFAULT 0,
  r2_gets          INTEGER NOT NULL DEFAULT 0,
  r2_bytes         INTEGER NOT NULL DEFAULT 0,
  state            TEXT NOT NULL DEFAULT 'ok',
  state_changed_at INTEGER,
  note             TEXT
) WITHOUT ROWID;

-- One row per (run day, step). `day` is the day the step works on for
-- fold/export/verify, and the run day for the purge/sweep/finalize steps.
CREATE TABLE IF NOT EXISTS maintenance_log (
  day          TEXT NOT NULL,
  step         TEXT NOT NULL,
  step_order   INTEGER NOT NULL,
  state        TEXT NOT NULL,
  cursor       TEXT,
  attempts     INTEGER NOT NULL DEFAULT 0,
  started      INTEGER,
  finished     INTEGER,
  rows_read    INTEGER NOT NULL DEFAULT 0,
  rows_written INTEGER NOT NULL DEFAULT 0,
  object_key   TEXT,
  checksum     TEXT,
  error        TEXT,
  PRIMARY KEY (day, step)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS archives (
  key         TEXT PRIMARY KEY,
  kind        TEXT NOT NULL,
  period      TEXT NOT NULL,
  segments    INTEGER NOT NULL,
  parts_json  TEXT NOT NULL,
  bytes       INTEGER NOT NULL,
  records     INTEGER NOT NULL,
  sha256      TEXT,
  created     INTEGER NOT NULL,
  verified_at INTEGER,
  expires     INTEGER,
  deleted_at  INTEGER
) WITHOUT ROWID;

-- Reserved for the licensing channel; empty in v1.
CREATE TABLE IF NOT EXISTS license_summary (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  tier     TEXT NOT NULL,
  installs INTEGER NOT NULL,
  sessions INTEGER NOT NULL,
  PRIMARY KEY (day, version, tier)
) WITHOUT ROWID;

-- Values and rows the allowlist refused, by client version. Written only when
-- there are any, so an ordinary upload costs nothing here.
CREATE TABLE IF NOT EXISTS ingest_refusals (
  day      TEXT NOT NULL,
  version  TEXT NOT NULL,
  rejected INTEGER NOT NULL,
  unknown  INTEGER NOT NULL,
  PRIMARY KEY (day, version)
) WITHOUT ROWID;

-- Past days waiting to be folded again from their raw batches or archive. A
-- day's raw rows are not purged while it is here.
CREATE TABLE IF NOT EXISTS replay_queue (
  day       TEXT PRIMARY KEY,
  requested INTEGER NOT NULL
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- Unrecognised marker names (POST /v1/telemetry/markers). No install id here:
-- a reporter is an HMAC over the install id and the key together, so two keys
-- cannot be traced to one install. For the same reason a reporter row says
-- only the month: with few users, a shared day would tie its rows together.
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS marker_candidates (
  norm_key         TEXT PRIMARY KEY,
  first_seen       TEXT NOT NULL,
  last_seen        TEXT NOT NULL,
  reporters        INTEGER NOT NULL,
  occurrences      INTEGER NOT NULL,
  ambiguous        INTEGER NOT NULL DEFAULT 0,
  taught_as        TEXT,
  taught_reporters INTEGER NOT NULL DEFAULT 0,
  kb_version       TEXT,
  resolver_version TEXT,
  suggested_id     TEXT,
  suggested_why    TEXT,
  status           TEXT NOT NULL DEFAULT 'new',
  resolved_id      TEXT,
  reviewed_by      TEXT,
  reviewed_at      INTEGER,
  notes            TEXT
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS marker_spellings (
  norm_key TEXT NOT NULL,
  spelling TEXT NOT NULL,
  n        INTEGER NOT NULL,
  PRIMARY KEY (norm_key, spelling)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS marker_reporters (
  norm_key    TEXT NOT NULL,
  reporter    TEXT NOT NULL,
  first_month TEXT NOT NULL,
  taught_as   TEXT,
  PRIMARY KEY (norm_key, reporter)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS marker_contexts (
  norm_key TEXT NOT NULL,
  product  TEXT NOT NULL,
  modality TEXT NOT NULL,
  n        INTEGER NOT NULL,
  PRIMARY KEY (norm_key, product, modality)
) WITHOUT ROWID;

-- ---------------------------------------------------------------------------
-- The documentation site's own use (POST /v1/telemetry/site): totals a day,
-- with nothing about who. `name` is a page's path for `view`, else one of a
-- fixed list (src/telemetry/site.ts).
-- ---------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS site_day (
  day   TEXT NOT NULL,
  site  TEXT NOT NULL,
  event TEXT NOT NULL,
  name  TEXT NOT NULL,
  n     INTEGER NOT NULL,
  PRIMARY KEY (day, site, event, name)
) WITHOUT ROWID;
