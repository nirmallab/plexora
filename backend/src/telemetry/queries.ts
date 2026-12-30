/**
 * Read models for the admin pages. Each returns plain JSON; the same object
 * renders as HTML or is sent as JSON depending on `Accept`.
 *
 * Every query ranges on a day-first primary key; the few that cannot (an
 * install's history, a fingerprint's series) are bounded to a window in SQL.
 * Filters are validated by regex before they reach a bind, never interpolated.
 *
 * Counts of installs come from the facts and are distinct installs; the rollups
 * can only add up install-days, and are labelled so. Every one of them carries
 * the class clause (classes.ts), which leaves out everything but released
 * builds in use unless the page is asked for another class.
 */
import { addDays, dayOf, type Env, knob, knobs } from '../env';
import { type Counters, budgetRatio, type Meter, stateFor } from './budget';
import { CLASS_SQL, CLASSES, type ClassFilter, classClause, INSTALL_DAYS, parseClass, type TrafficClass } from './classes';
import { addBins, binsOf, percentile } from './hist';
import { VECTORS } from './schema';

export interface Filters {
  from: string;
  to: string;
  version: string | null;
  launch_mode: string | null;
  deployment: string | null;
  class: ClassFilter;
}

const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
const TOKEN_RE = /^[0-9A-Za-z._+-]{1,48}$/;

/** The last day that has been folded; today never has been, so a page ends here unless asked. */
export async function lastFolded(meter: Meter): Promise<string | null> {
  const row = await meter.first<{ day: string }>(
    meter.prepare(`SELECT day FROM maintenance_log WHERE step = 'fold' AND state = 'done' ORDER BY day DESC LIMIT 1`),
  );
  return row?.day ?? null;
}

export function parseFilters(query: Record<string, string | undefined>, lastDay: string, defaultDays = 30): Filters {
  const to = query.to && DAY_RE.test(query.to) ? query.to : lastDay;
  let from = query.from && DAY_RE.test(query.from) ? query.from : addDays(to, -(defaultDays - 1));
  if (from > to) from = to;
  if (from < addDays(to, -400)) from = addDays(to, -400);
  const token = (value: string | undefined) => (value && TOKEN_RE.test(value) ? value : null);
  return { from, to, version: token(query.version), launch_mode: token(query.launch_mode), deployment: token(query.deployment), class: parseClass(query.class) };
}

/** `AND version = ?n` style clauses for the filters a table has. */
function where(filters: Filters, columns: ('version' | 'launch_mode' | 'deployment')[], start: number, prefix = ''): { sql: string; binds: unknown[] } {
  const parts: string[] = [];
  const binds: unknown[] = [];
  for (const column of columns) {
    const value = filters[column];
    if (value === null) continue;
    binds.push(value);
    parts.push(`AND ${prefix}${column} = ?${start + binds.length - 1}`);
  }
  return { sql: parts.join(' '), binds };
}

function daysBetween(from: string, to: string): string[] {
  const out: string[] = [];
  for (let day = from; day <= to; day = addDays(day, 1)) out.push(day);
  return out;
}

// ---------------------------------------------------------------------------

/** Install-days of the range that pass every filter: the FROM and WHERE most counts share. */
function installDays(f: Filters, join = '') {
  const w = where(f, ['version', 'launch_mode', 'deployment'], 4, 'f.');
  return {
    from: `${join ? `${join} JOIN fact_install_day f ON f.day = x.day AND f.install_id = x.install_id
      LEFT JOIN install_traffic t ON t.install_id = x.install_id` : INSTALL_DAYS}
      WHERE ${join ? 'x' : 'f'}.day >= ?1 AND ${join ? 'x' : 'f'}.day <= ?2 ${classClause(f.class, 3).sql} ${w.sql}`,
    binds: [f.from, f.to, f.class, ...w.binds] as unknown[],
  };
}

export async function usage(meter: Meter, f: Filters) {
  const range = installDays(f);
  const run = <T>(sql: string) => meter.all<T>(meter.prepare(sql).bind(...range.binds));
  const active = await run<{ day: string; installs: number; sessions: number; errors: number }>(
    `SELECT f.day, COUNT(*) AS installs, SUM(f.sessions) AS sessions, SUM(f.errors) AS errors FROM ${range.from}
     GROUP BY f.day ORDER BY f.day`,
  );
  const distinct = async (from: string) => {
    const window = installDays({ ...f, from });
    const row = await meter.first<{ n: number }>(
      meter.prepare(`SELECT COUNT(DISTINCT f.install_id) AS n FROM ${window.from}`).bind(...window.binds),
    );
    return row?.n ?? 0;
  };
  // Per install: how many days of the range it was active, and whether it was first seen in it.
  const people = await run<{ first: string; days: number; fresh: number }>(
    `SELECT MIN(f.day) AS first, COUNT(*) AS days,
       COALESCE((SELECT i.first_seen >= unixepoch(?1) FROM installs i WHERE i.install_id = f.install_id), 0) AS fresh
     FROM ${range.from} GROUP BY f.install_id`,
  );
  const versions = await run<Record<string, unknown>>(
    `SELECT COALESCE(f.version, '') AS version, COUNT(DISTINCT f.install_id) AS installs, COUNT(*) AS install_days,
       MIN(f.day) AS first, MAX(f.day) AS last FROM ${range.from} GROUP BY 1`,
  );
  const split = async (column: 'launch_mode' | 'deployment' | 'os' | 'country') =>
    run<{ name: string; installs: number }>(
      `SELECT COALESCE(NULLIF(f.${column}, ''), '(unknown)') AS name, COUNT(DISTINCT f.install_id) AS installs
       FROM ${range.from} GROUP BY 1 ORDER BY installs DESC, name`,
    );

  // What the class filter leaves out, so nothing is hidden without saying so.
  const everything = installDays({ ...f, class: 'all' });
  const found = await meter.all<{ class: TrafficClass; installs: number; install_days: number }>(
    meter
      .prepare(`SELECT ${CLASS_SQL} AS class, COUNT(DISTINCT f.install_id) AS installs, COUNT(*) AS install_days FROM ${everything.from} GROUP BY 1`)
      .bind(...everything.binds),
  );
  // A version that looks released and is not registered: its users count as development until it is.
  const unregistered = await meter.all<{ version: string; installs: number }>(
    meter
      .prepare(
        `SELECT f.version, COUNT(DISTINCT f.install_id) AS installs FROM ${everything.from}
           AND f.install_kind IS NOT 'editable' AND f.version NOT LIKE '%.dev%' AND f.version NOT LIKE '%+%'
           AND NOT EXISTS (SELECT 1 FROM releases rel WHERE rel.version = f.version)
         GROUP BY 1 ORDER BY 1`,
      )
      .bind(...everything.binds),
  );
  const byDay = new Map(active.map((row) => [row.day, row]));
  const newByDay = new Map<string, number>();
  for (const row of people) if (row.fresh) newByDay.set(row.first, (newByDay.get(row.first) ?? 0) + 1);
  return {
    filters: f,
    dau: byDay.get(f.to)?.installs ?? 0,
    wau: await distinct(addDays(f.to, -6)),
    mau: await distinct(addDays(f.to, -29)),
    installs: people.length,
    returning: people.filter((row) => row.days >= 2).length,
    new_installs: people.filter((row) => row.fresh).length,
    daily: daysBetween(f.from, f.to).map((day) => ({
      day,
      installs: byDay.get(day)?.installs ?? 0,
      sessions: byDay.get(day)?.sessions ?? 0,
      errors: byDay.get(day)?.errors ?? 0,
      new_installs: newByDay.get(day) ?? 0,
    })),
    classes: CLASSES.map((name) => {
      const row = found.find((r) => r.class === name);
      return { class: name, installs: row?.installs ?? 0, install_days: row?.install_days ?? 0 };
    }),
    unregistered,
    versions,
    launch_mode: await split('launch_mode'),
    deployment: await split('deployment'),
    os: await split('os'),
    country: await split('country'),
  };
}

/** The WHERE of a rollup table, class clause included. */
function rollupRange(f: Filters) {
  const w = where(f, ['version'], 4);
  return {
    sql: `day >= ?1 AND day <= ?2 ${classClause(f.class, 3, 'class').sql} ${w.sql}`,
    binds: [f.from, f.to, f.class, ...w.binds] as unknown[],
  };
}

export async function data(meter: Meter, f: Filters) {
  const w = rollupRange(f);
  const modalities = await meter.all(
    meter
      .prepare(
        `SELECT modality, image_kind, run_format, table_kind, SUM(n) AS n, SUM(installs) AS installs, SUM(distributed) AS distributed
         FROM rollup_modality_day WHERE ${w.sql} GROUP BY 1, 2, 3, 4 ORDER BY n DESC`,
      )
      .bind(...w.binds),
  );
  const scale = await meter.all<{ dim: string; band: string; n: number }>(
    meter
      .prepare(
        `SELECT dim, band, SUM(n) AS n FROM rollup_scale_day WHERE ${w.sql} GROUP BY 1, 2`,
      )
      .bind(...w.binds),
  );
  const labels = (VECTORS.band10_labels as string[]).concat(VECTORS.pow2_labels as string[]);
  const dims = new Map<string, { band: string; n: number }[]>();
  for (const row of scale) {
    const list = dims.get(row.dim) ?? [];
    list.push({ band: row.band, n: row.n });
    dims.set(row.dim, list);
  }
  for (const list of dims.values()) list.sort((a, b) => labels.indexOf(a.band) - labels.indexOf(b.band));
  return { filters: f, modalities, scale: Object.fromEntries(dims) };
}

function withPercentiles<T extends Record<string, unknown>>(row: T) {
  const bins = binsOf(row);
  return { ...row, p50: percentile(bins, 0.5), p95: percentile(bins, 0.95) };
}

export async function features(meter: Meter, f: Filters) {
  const w = rollupRange(f);
  const bins = Array.from({ length: VECTORS.hist_bins }, (_, i) => `SUM(b${i}) AS b${i}`).join(', ');
  const run = (sql: string) => meter.all<Record<string, unknown>>(meter.prepare(sql).bind(...w.binds));
  const range = w.sql;
  const plugins = await run(
    `SELECT plugin, SUM(opens) AS opens, SUM(closes) AS closes, SUM(load_failed) AS load_failed, SUM(installs) AS installs, ${bins}
     FROM rollup_tool_day WHERE ${range} GROUP BY 1 ORDER BY opens DESC`,
  );
  const uses = installDays(f, 'fact_feature_day x');
  const used = (
    await meter.all<Record<string, unknown> & { feature: string; n: number }>(
      meter
        .prepare(
          `SELECT x.feature, SUM(x.n) AS n, COUNT(DISTINCT CASE WHEN x.n > 0 THEN x.install_id END) AS installs,
             SUM(CASE WHEN x.driver = 'ui' THEN 0 ELSE x.n END) AS other_drivers, SUM(x.ok) AS ok, SUM(x.failed) AS failed,
             SUM(x.cancelled) AS cancelled, SUM(x.abandoned) AS abandoned, SUM(x.refused) AS refused,
             SUM(x.undo) AS undo, SUM(x.repeats) AS repeats, SUM(x.lock_shown) AS lock_shown, SUM(x.lock_clicked) AS lock_clicked,
             SUM(x.errors_shown) AS errors_shown, SUM(x.help) AS help
           FROM ${uses.from} GROUP BY 1 ORDER BY n DESC, x.feature`,
        )
        .bind(...uses.binds),
    )
  ).map((row) => {
    const known = VECTORS.catalogue.features[row.feature];
    return { ...row, label: known?.label ?? row.feature, plugin: known?.plugin ?? '', kind: known?.kind ?? 'action' };
  });
  const functions = await run(
    `SELECT source, fn, SUM(n) AS n, SUM(err) AS err, SUM(installs) AS installs, ${bins}
     FROM rollup_function_day WHERE ${range} GROUP BY 1, 2 ORDER BY n DESC LIMIT 200`,
  );
  const capabilities = await run(
    `SELECT capability, owner, SUM(ok) AS ok, SUM(err) AS err, SUM(refused) AS refused, SUM(nested) AS nested,
       SUM(installs) AS installs, ${bins} FROM rollup_capability_day WHERE ${range} GROUP BY 1, 2 ORDER BY ok + err DESC`,
  );
  const transitions = await run(
    `SELECT from_cap, to_cap, SUM(n) AS n FROM rollup_transition_day WHERE ${range} GROUP BY 1, 2 ORDER BY n DESC LIMIT 30`,
  );
  const turnedAway = refusals(
    await run(
      `SELECT version, metric, dims_key, SUM(n) AS n FROM rollup_perf_day
       WHERE ${range} AND metric IN ('agent.refusal.n', 'agent.refusal.repeated', 'agent.refusal.ended') GROUP BY 1, 2, 3`,
    ),
  );
  // Friction alone (a lock shown, say) is not a use.
  const usedIds = new Set(used.filter((row) => row.n > 0).map((row) => row.feature));
  return {
    filters: f,
    plugins: plugins.map(withPercentiles),
    features: used,
    unused: Object.keys(VECTORS.catalogue.features).filter((id) => !usedIds.has(id)),
    functions: functions.map(withPercentiles),
    capabilities: capabilities.map(withPercentiles),
    transitions,
    ...turnedAway,
  };
}

const dimsOf = (key: unknown): Record<string, string> =>
  Object.fromEntries(
    String(key)
      .split(';')
      .filter(Boolean)
      .map((pair) => pair.split('=') as [string, string]),
  );

/**
 * Agent calls that did not do what they were asked, one row per line of the
 * source and version (a line moves between versions), most first; and per
 * capability how the turns that met one ended.
 */
export function refusals(rows: Record<string, any>[]) {
  const places = new Map<string, Record<string, any>>();
  const ends = new Map<string, { name: string; recovered: number; stuck: number; repeated: number }>();
  for (const row of rows) {
    const d = dimsOf(row.dims_key);
    const name = d.name ?? '';
    if (row.metric === 'agent.refusal.n') {
      const { tool, kind, code, place, line, why } = d;
      const key = `${row.version}|${row.dims_key}`;
      const held = places.get(key) ?? { name, tool, kind, code, place, line, why, version: row.version, n: 0 };
      held.n += Number(row.n);
      places.set(key, held);
      continue;
    }
    const end = ends.get(name) ?? { name, recovered: 0, stuck: 0, repeated: 0 };
    if (row.metric === 'agent.refusal.repeated') end.repeated += Number(row.n);
    else if (d.how === 'recovered') end.recovered += Number(row.n);
    else end.stuck += Number(row.n);
    ends.set(name, end);
  }
  return {
    refusals: [...places.values()].sort((a, b) => b.n - a.n).slice(0, 200),
    refusal_ends: [...ends.values()].sort((a, b) => b.stuck - a.stuck || b.repeated - a.repeated),
  };
}

/** Axes the performance page can re-aggregate by: keys that appear in dims_key. */
export const PERF_AXES = ['none', 'runtime', 'path', 'label_renderer', 'browser', 'major', 'os', 'gpu', 'route', 'family', 'kind', 'source', 'modality', 'tool', 'status'];

export async function performance(meter: Meter, f: Filters, axis: string) {
  const w = rollupRange(f);
  const rows = await meter.all<Record<string, any>>(
    meter
      .prepare(`SELECT * FROM rollup_perf_day WHERE ${w.sql}`)
      .bind(...w.binds),
  );
  const safeAxis = PERF_AXES.includes(axis) ? axis : 'none';
  const groups = new Map<string, { metric: string; value: string; n: number; ok: number; err: number; max: number | null; bins: number[] }>();
  for (const row of rows) {
    if (String(row.metric).startsWith('agent.refusal')) continue; // no timing: on the Features page
    const dims = dimsOf(row.dims_key);
    const value = safeAxis === 'none' ? '' : dims[safeAxis] ?? '(none)';
    const key = `${row.metric}|${value}`;
    const group = groups.get(key) ?? { metric: row.metric, value, n: 0, ok: 0, err: 0, max: null, bins: new Array(VECTORS.hist_bins).fill(0) };
    group.n += row.n;
    group.ok += row.ok;
    group.err += row.err;
    if (row.max !== null) group.max = Math.max(group.max ?? 0, row.max);
    group.bins = addBins(group.bins, binsOf(row));
    groups.set(key, group);
  }
  const metrics = [...groups.values()]
    .map((g) => ({
      ...g,
      p50: percentile(g.bins, 0.5, undefined, g.max),
      p95: percentile(g.bins, 0.95, undefined, g.max),
      failure_rate: g.n ? g.err / g.n : 0,
    }))
    .sort((a, b) => a.metric.localeCompare(b.metric) || a.value.localeCompare(b.value));

  // Version vs previous, paired bands, for the headline metric.
  const versions = new Map<string, number[]>();
  for (const row of rows.filter((r) => r.metric === 'render.summary.tile_ms')) {
    versions.set(row.version, addBins(versions.get(row.version) ?? new Array(VECTORS.hist_bins).fill(0), binsOf(row)));
  }
  const byVersion = [...versions.entries()]
    .map(([version, bins]) => ({ version, bins, p50: percentile(bins, 0.5), p95: percentile(bins, 0.95) }))
    .sort((a, b) => a.version.localeCompare(b.version, undefined, { numeric: true }));
  return { filters: f, axis: safeAxis, axes: PERF_AXES, metrics, tile_load_by_version: byVersion, labels: VECTORS.ms_labels };
}

export async function errors(meter: Meter, f: Filters) {
  const range = installDays(f, 'fact_error_day x');
  const rows = await meter.all<Record<string, unknown>>(
    meter
      .prepare(
        `SELECT x.fp, SUM(x.n) AS count, COUNT(DISTINCT x.install_id) AS installs, r.side, r.exception, r.component, r.route,
           r.action, r.file, r.plugin, r.first_seen, r.first_version, r.last_seen, r.last_version, r.muted_at
         FROM ${range.from.replace('fact_error_day x', 'fact_error_day x LEFT JOIN error_fingerprints r ON r.fp = x.fp')}
         GROUP BY x.fp ORDER BY r.muted_at IS NOT NULL, count DESC LIMIT 200`,
      )
      .bind(...range.binds),
  );
  return { filters: f, errors: rows };
}

export async function errorDetail(meter: Meter, fp: string, now: number, filter: ClassFilter = 'customer') {
  if (!/^[0-9a-f]{8}(?:[0-9a-f]{8})?$/.test(fp)) return null;
  const registry = await meter.first(meter.prepare('SELECT * FROM error_fingerprints WHERE fp = ?1').bind(fp));
  if (!registry) return null;
  // The key is day-first: bound the scan to 60 days.
  const from = addDays(dayOf(now), -60);
  const join = `fact_error_day x JOIN fact_install_day f ON f.day = x.day AND f.install_id = x.install_id
    LEFT JOIN install_traffic t ON t.install_id = x.install_id
    WHERE x.day >= ?1 AND x.fp = ?2 ${classClause(filter, 3).sql}`;
  const series = await meter.all(
    meter
      .prepare(
        `SELECT x.day, COALESCE(f.version, '') AS version, SUM(x.n) AS n, COUNT(*) AS installs FROM ${join}
         GROUP BY 1, 2 ORDER BY 1, 2`,
      )
      .bind(from, fp, filter),
  );
  const installs = await meter.first<{ n: number }>(
    meter.prepare(`SELECT COUNT(DISTINCT x.install_id) AS n FROM ${join}`).bind(from, fp, filter),
  );
  return { registry, series, installs: installs?.n ?? 0, class: filter };
}

export async function budget(meter: Meter, env: Env, now: number) {
  const today = dayOf(now);
  const rows = await meter.all<Record<string, any>>(
    meter.prepare('SELECT * FROM budget_daily WHERE day >= ?1 ORDER BY day').bind(addDays(today, -13)),
  );
  const row = rows.find((r) => r.day === today) ?? null;
  const counters: Counters = {
    requests: Number(row?.requests ?? 0),
    d1_rows_read: Number(row?.d1_rows_read ?? 0),
    d1_rows_written: Number(row?.d1_rows_written ?? 0),
  };
  const r2 = await meter.first<{ bytes: number | null; count: number; oldest: string | null }>(
    meter.prepare(`SELECT SUM(bytes) AS bytes, COUNT(*) AS count, MIN(period) AS oldest FROM archives WHERE deleted_at IS NULL AND kind = 'daily'`),
  );
  const oldestBatch = await meter.first<{ day: string }>(meter.prepare('SELECT day FROM batches ORDER BY day LIMIT 1'));
  const steps = await meter.all(
    meter
      .prepare(`SELECT * FROM maintenance_log WHERE day >= ?1 AND state NOT IN ('done', 'skipped') ORDER BY day, step_order`)
      .bind(addDays(today, -30)),
  );
  const refusals = await meter.all(
    meter
      .prepare(
        `SELECT version, SUM(rejected) AS rejected, SUM(unknown) AS unknown, MAX(day) AS last FROM ingest_refusals
         WHERE day >= ?1 GROUP BY version ORDER BY rejected + unknown DESC LIMIT 50`,
      )
      .bind(addDays(today, -13)),
  );
  const replay = await meter.first<{ n: number; next: string | null }>(meter.prepare('SELECT COUNT(*) AS n, MIN(day) AS next FROM replay_queue'));
  const lastBackup = await meter.first(
    meter.prepare(`SELECT day, state, finished, error FROM maintenance_log WHERE day >= ?1 AND step = 'verify' ORDER BY day DESC LIMIT 1`).bind(addDays(today, -30)),
  );
  const month = today.slice(0, 7);
  const monthRows = rows.filter((r) => String(r.day).startsWith(month));
  const k = knobs(env);
  return {
    day: today,
    state: stateFor(env, counters),
    ratio: budgetRatio(env, counters),
    today: row,
    meters: [
      { name: 'Worker requests', used: counters.requests, share: k.WORKER_REQUEST_BUDGET, platform: 100000 },
      { name: 'D1 rows written', used: counters.d1_rows_written, share: k.D1_WRITE_BUDGET, platform: 100000 },
      { name: 'D1 rows read', used: counters.d1_rows_read, share: k.D1_READ_BUDGET, platform: 5000000 },
    ],
    thresholds: { warn: k.BUDGET_WARN, aggregate: k.BUDGET_AGGREGATE, reduce: k.BUDGET_REDUCE, critical: k.BUDGET_CRITICAL, stop: k.BUDGET_STOP },
    bytes_in: Number(row?.bytes_in ?? 0),
    r2: {
      bytes: Number(r2?.bytes ?? 0),
      archives: r2?.count ?? 0,
      target: k.R2_TARGET_BYTES,
      warn: k.R2_WARN_BYTES,
      aggressive: k.R2_AGGRESSIVE_BYTES,
      hard: k.R2_HARD_BYTES,
      class_a_this_month_seen: monthRows.reduce((sum, r) => sum + Number(r.r2_puts ?? 0), 0),
      class_b_this_month_seen: monthRows.reduce((sum, r) => sum + Number(r.r2_gets ?? 0), 0),
    },
    write_ratio_14d: rows.map((r) => ({ day: r.day, ratio: Number(r.d1_rows_written ?? 0) / k.D1_WRITE_BUDGET })),
    oldest_batch_day: oldestBatch?.day ?? null,
    oldest_archive_day: r2?.oldest ?? null,
    next_purge_day: oldestBatch ? addDays(oldestBatch.day, knob(env, 'BATCH_RETENTION_DAYS') + 1) : null,
    last_backup: lastBackup,
    open_steps: steps,
    refusals,
    replay: { days: replay?.n ?? 0, next: replay?.next ?? null },
    knobs: k,
  };
}

export async function backups(meter: Meter) {
  const rows = await meter.all(
    meter.prepare(
      `SELECT key, kind, period, segments, bytes, records, sha256, created, verified_at, expires, deleted_at
       FROM archives ORDER BY created DESC LIMIT 500`,
    ),
  );
  const failed = await meter.all(
    meter.prepare(`SELECT day, step, state, error, finished FROM maintenance_log WHERE state = 'failed' ORDER BY day DESC LIMIT 50`),
  );
  return { archives: rows, failed };
}

export async function install(meter: Meter, id: string, now: number) {
  if (!/^[0-9a-f]{32}$/.test(id)) return null;
  const row = await meter.first(meter.prepare('SELECT * FROM installs WHERE install_id = ?1').bind(id));
  if (!row) return null;
  // No install_id index on the facts by design: bounded to 90 days. One install
  // is looked at whatever its class is, and each day says which it was.
  const days = await meter.all(
    meter
      .prepare(`SELECT f.*, ${CLASS_SQL} AS class FROM ${INSTALL_DAYS} WHERE f.day >= ?1 AND f.install_id = ?2 ${classClause('all', 3).sql} ORDER BY f.day`)
      .bind(addDays(dayOf(now), -90), id, 'all'),
  );
  const traffic = await meter.first<{ internal: number; marked: number }>(
    meter.prepare('SELECT internal, marked FROM install_traffic WHERE install_id = ?1').bind(id),
  );
  return { install: row, days, internal: Boolean(traffic?.internal), marked: Boolean(traffic?.marked) };
}

const SITE_TOP = 200;

/** The documentation site's totals. Views and visits, not people: nothing it sends says who. */
export async function site(meter: Meter, f: Filters) {
  const range = [f.from, f.to];
  const daily = await meter.all<{ day: string; views: number; arrivals: number }>(
    meter.prepare(`SELECT day, SUM(CASE WHEN event = 'view' THEN n ELSE 0 END) AS views, SUM(CASE WHEN event = 'arrival' THEN n ELSE 0 END) AS arrivals
       FROM site_day WHERE site = 'docs' AND day >= ?1 AND day <= ?2 GROUP BY day`).bind(...range),
  );
  const byDay = new Map(daily.map((row) => [row.day, row]));
  const rows = await meter.all<{ event: string; name: string; n: number }>(
    meter.prepare(`SELECT event, name, SUM(n) AS n FROM site_day WHERE site = 'docs' AND day >= ?1 AND day <= ?2 AND event <> 'view'
       GROUP BY event, name ORDER BY n DESC, name`).bind(...range),
  );
  const pages = await meter.all<{ name: string; n: number }>(
    meter.prepare(`SELECT name, SUM(n) AS n FROM site_day WHERE site = 'docs' AND day >= ?1 AND day <= ?2 AND event = 'view'
       GROUP BY name ORDER BY n DESC, name LIMIT ${SITE_TOP}`).bind(...range),
  );
  const of = (event: string) => rows.filter((row) => row.event === event).map(({ name, n }) => ({ name, n: Number(n) }));
  return {
    filters: f,
    daily: daysBetween(f.from, f.to).map((day) => ({ day, views: Number(byDay.get(day)?.views ?? 0), arrivals: Number(byDay.get(day)?.arrivals ?? 0) })),
    pages,
    arrivals: of('arrival'),
    downloads: of('download'),
    searches: of('search'),
    opened: of('open'),
    copied: of('copy'),
    missing: of('missing'),
  };
}
