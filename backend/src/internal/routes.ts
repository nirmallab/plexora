/**
 * /internal/*: what the BioCognia platform (bioc-core) reads from this service
 * over a service binding, and the two things it may do: review a marker name
 * and erase installs.
 *
 * The same paths are reachable on the public host, so the header secret is the
 * door and not the binding. Without it, or on a deploy that has none set,
 * every path here answers exactly as a path that does not exist.
 *
 * Rows go out as they are stored, every traffic class included, with the facts
 * the class is made of: the platform knows accounts and decides for itself.
 * Lists are pages by primary key; `next` is an opaque cursor, null at the end.
 */
import { type Context, Hono } from 'hono';

import { addDays, dayOf, nowSeconds } from '../env';
import { type AppEnv, jsonError, NO_STORE, readJson } from '../http';
import { addPending, Meter } from '../telemetry/budget';
import { buildClassSql, CLASS_SQL, CLASSES, EPHEMERAL_SQL, INSTALL_DAYS, INTERNAL_SQL } from '../telemetry/classes';
import { ERASE_MAX, eraseInstalls } from '../telemetry/erase';
import { FACT_TABLES } from '../telemetry/facts';
import { markerKey } from '../telemetry/markers';
import { VECTORS, VECTORS_FINGERPRINT } from '../telemetry/schema';
import { base64url, base64urlDecode, safeEqual } from '../telemetry/tokens';

type C = Context<AppEnv>;

export const internal = new Hono<AppEnv>();

const MAX_LIMIT = 2000;
const DAY_RE = /^\d{4}-\d{2}-\d{2}$/;
const ID_RE = /^[0-9a-f]{32}$/;

internal.use('*', async (c, next) => {
  const secret = c.env.INTERNAL_SECRET;
  const given = c.req.header('X-Internal-Secret') ?? '';
  const known = typeof secret === 'string' && secret !== '';
  // Compared even when nothing is set, so both refusals take the same work.
  const equal = await safeEqual(given, known ? secret : 'unset');
  if (!known || !equal) return jsonError(c, 404, 'Not found.');
  const meter = new Meter(c.env.TELEMETRY_DB);
  c.set('meter', meter);
  await next();
  // Metered on this isolate's next budget write: a page of rows costs no write of its own.
  addPending('d1_rows_read', meter.reads);
  addPending('d1_rows_written', meter.writes);
});

// ---------------------------------------------------------------------------
// Paging
// ---------------------------------------------------------------------------

function limitOf(c: C): number {
  const n = Number(c.req.query('limit') ?? MAX_LIMIT);
  return Number.isInteger(n) && n >= 1 ? Math.min(n, MAX_LIMIT) : MAX_LIMIT;
}

/** The key values a cursor holds, null for the first page, or false when it is not one of ours. */
function cursorOf(c: C, width: number): (string | number)[] | null | false {
  const raw = c.req.query('after');
  if (!raw) return null;
  try {
    const value: unknown = JSON.parse(new TextDecoder().decode(base64urlDecode(raw)));
    const ok = Array.isArray(value) && value.length === width && value.every((v) => typeof v === 'string' || typeof v === 'number');
    return ok ? (value as (string | number)[]) : false;
  } catch {
    return false;
  }
}

function pageOf(rows: Record<string, unknown>[], key: string[], limit: number) {
  const last = rows[rows.length - 1];
  const next = last && rows.length === limit ? base64url(new TextEncoder().encode(JSON.stringify(key.map((k) => last[k])))) : null;
  return { rows, next };
}

/** `AND (a, b) > (?n, ?n+1)`, or nothing on the first page. */
function afterClause(columns: string[], cursor: unknown[] | null, start: number): string {
  return cursor ? `AND (${columns.join(', ')}) > (${columns.map((_, i) => `?${start + i}`).join(', ')})` : '';
}

const json = (c: C, body: object) => c.json(body, 200, NO_STORE);

// ---------------------------------------------------------------------------
// Facts
// ---------------------------------------------------------------------------

const PUBLIC_TABLES: Record<string, string> = {
  install_day: 'fact_install_day',
  feature_day: 'fact_feature_day',
  flow_day: 'fact_flow_day',
  dataset_day: 'fact_dataset_day',
  decision_day: 'fact_decision',
  error_day: 'fact_error_day',
  friction_day: 'fact_friction_day',
};

const INSTALL_DAY_COLUMNS = `f.day, f.install_id, f.version, f.install_kind, f.launch_mode, f.deployment, f.os, f.country,
  f.license_tier, f.mode, ${buildClassSql('f')} AS build_class, COALESCE(f.run_class, 'interactive') AS run_class,
  ${INTERNAL_SQL} AS internal, ${EPHEMERAL_SQL} AS ephemeral, f.sessions, f.active_minutes, f.datasets_opened,
  f.own_datasets, f.qualifying_actions, f.workflows_completed, f.errors, f.crashed`;

internal.get('/facts/:table', async (c) => {
  const name = c.req.param('table');
  const table = Object.prototype.hasOwnProperty.call(PUBLIC_TABLES, name) ? PUBLIC_TABLES[name]! : null;
  if (!table) return jsonError(c, 404, 'Unknown table.');
  const day = c.req.query('day') ?? '';
  if (!DAY_RE.test(day)) return jsonError(c, 400, 'day must be YYYY-MM-DD.');
  const key = FACT_TABLES[table]!;
  const cursor = cursorOf(c, key.length);
  if (cursor === false) return jsonError(c, 400, 'Not a cursor.');
  const limit = limitOf(c);
  const columns = key.map((k) => `f.${k}`);
  const [select, from] = table === 'fact_install_day' ? [INSTALL_DAY_COLUMNS, INSTALL_DAYS] : ['f.*', `${table} f`];
  const rows = await c.var.meter.all<Record<string, unknown>>(
    c.var.meter
      .prepare(`SELECT ${select} FROM ${from} WHERE f.day = ?1 ${afterClause(columns, cursor, 3)} ORDER BY ${columns.join(', ')} LIMIT ?2`)
      .bind(day, limit, ...(cursor ?? [])),
  );
  return json(c, pageOf(rows, key, limit));
});

const INSTALLS_SELECT = `SELECT i.install_id, i.first_seen, i.last_seen, i.last_active_day, i.days_active, i.version, i.python, i.os,
    i.arch, i.launch_mode, i.deployment, i.scheduler, i.install_kind, i.mode, i.country, i.license_tier, i.erased_at,
    ${buildClassSql('i')} AS build_class, COALESCE(t.run_class, 'interactive') AS run_class,
    MAX(COALESCE(t.internal, 0), COALESCE(t.marked, 0)) AS internal, COALESCE(t.ephemeral, 1) AS ephemeral
  FROM installs i LEFT JOIN install_traffic t ON t.install_id = i.install_id`;

internal.get('/installs', async (c) => {
  const ids = c.req.query('ids');
  if (ids !== undefined) {
    const list = ids.split(',').filter(Boolean);
    if (list.length > ERASE_MAX || !list.every((id) => ID_RE.test(id))) return jsonError(c, 400, `ids must be at most ${ERASE_MAX} install ids.`);
    const rows = await c.var.meter.all(
      c.var.meter.prepare(`${INSTALLS_SELECT} WHERE i.install_id IN (SELECT value FROM json_each(?1)) ORDER BY i.install_id`).bind(JSON.stringify(list)),
    );
    return json(c, { rows, next: null });
  }
  const cursor = cursorOf(c, 1);
  if (cursor === false) return jsonError(c, 400, 'Not a cursor.');
  const limit = limitOf(c);
  const rows = await c.var.meter.all<Record<string, unknown>>(
    c.var.meter.prepare(`${INSTALLS_SELECT} WHERE i.install_id > ?2 ORDER BY i.install_id LIMIT ?1`).bind(limit, cursor?.[0] ?? ''),
  );
  return json(c, pageOf(rows, ['install_id'], limit));
});

internal.get('/milestones', async (c) => {
  const key = ['install_id', 'milestone'];
  const cursor = cursorOf(c, key.length);
  if (cursor === false) return jsonError(c, 400, 'Not a cursor.');
  const limit = limitOf(c);
  const rows = await c.var.meter.all<Record<string, unknown>>(
    c.var.meter
      .prepare(
        `SELECT install_id, milestone, first_day, version FROM install_milestones WHERE true ${afterClause(key, cursor, 2)}
         ORDER BY install_id, milestone LIMIT ?1`,
      )
      .bind(limit, ...(cursor ?? [])),
  );
  return json(c, pageOf(rows, key, limit));
});

/**
 * How far the facts reach, and what they are made with. `refolded` lists past
 * days folded again in the last two weeks, which a reader keeping a copy has to
 * read again. The counts are over the 30 days to `folded_through`.
 */
internal.get('/status', async (c) => {
  const m = c.var.meter;
  const today = dayOf(nowSeconds());
  const folded = await m.first<{ day: string | null }>(
    m.prepare(
      `SELECT MAX(day) AS day FROM maintenance_log l WHERE step = 'fold' AND state = 'done'
         AND EXISTS (SELECT 1 FROM maintenance_log x WHERE x.day = l.day AND x.step = 'facts' AND x.state = 'done')`,
    ),
  );
  const through = folded?.day ?? null;
  const to = through ?? today;
  const from = addDays(to, -29);
  const [counts, refused, refolded] = await m.batch([
    m
      .prepare(
        `SELECT ${CLASS_SQL} AS class, COUNT(DISTINCT f.install_id) AS installs FROM ${INSTALL_DAYS}
         WHERE f.day >= ?1 AND f.day <= ?2 GROUP BY 1`,
      )
      .bind(from, to),
    m
      .prepare('SELECT COALESCE(SUM(rejected), 0) AS rejected, COALESCE(SUM(unknown), 0) AS unknown FROM ingest_refusals WHERE day >= ?1')
      .bind(from),
    m
      .prepare(
        `SELECT l.day, l.finished FROM maintenance_log l WHERE l.step = 'fold' AND l.state = 'done' AND l.finished >= ?1
           AND EXISTS (SELECT 1 FROM maintenance_log x WHERE x.day = l.day AND x.step = 'replay' AND x.state = 'done')
         ORDER BY l.day`,
      )
      .bind(nowSeconds() - 14 * 86400),
  ]);
  const classes = Object.fromEntries(CLASSES.map((name) => [name, 0]));
  for (const row of (counts?.results ?? []) as { class: string; installs: number }[]) classes[row.class] = row.installs;
  const totals = (refused?.results[0] ?? {}) as { rejected?: number; unknown?: number };
  return json(c, {
    folded_through: through,
    vectors: VECTORS_FINGERPRINT,
    classes,
    rejected: totals.rejected ?? 0,
    unknown: totals.unknown ?? 0,
    refolded: refolded?.results ?? [],
  });
});

internal.get('/catalogue', (c) => json(c, VECTORS.catalogue));

// ---------------------------------------------------------------------------
// Marker names
// ---------------------------------------------------------------------------

const MARKER_STATUSES = ['new', 'proposed_alias', 'proposed_new', 'technical', 'blocked', 'shipped', 'deferred'];

/**
 * Review order: how many installs met the name, then how often, fading by the
 * weeks since it was last seen; installs that taught it the same marker count
 * most. Whole numbers, so a page's cursor compares exactly.
 */
const PRIORITY = `CAST((100.0 * reporters + 200 * taught_reporters + 10 * MIN(occurrences, 50))
  / (1.0 + MAX(0, julianday(?1) - julianday(last_seen)) / 28.0) AS INTEGER)`;

const parsed = (row: Record<string, unknown>) => ({
  ...row,
  spellings: JSON.parse(String(row.spellings ?? '[]')) as unknown[],
  contexts: JSON.parse(String(row.contexts ?? '[]')) as unknown[],
});

const MARKER_DETAIL = `(SELECT json_group_array(json_object('spelling', s.spelling, 'n', s.n)) FROM
      (SELECT spelling, n FROM marker_spellings WHERE norm_key = c.norm_key ORDER BY n DESC, spelling LIMIT 20) s) AS spellings,
    (SELECT json_group_array(json_object('product', x.product, 'modality', x.modality, 'n', x.n)) FROM
      (SELECT product, modality, n FROM marker_contexts WHERE norm_key = c.norm_key ORDER BY n DESC LIMIT 20) x) AS contexts`;

internal.get('/markers', async (c) => {
  const status = c.req.query('status') ?? 'new';
  if (status !== 'all' && !MARKER_STATUSES.includes(status)) return jsonError(c, 400, 'Unknown status.');
  const cursor = cursorOf(c, 2);
  if (cursor === false) return jsonError(c, 400, 'Not a cursor.');
  const limit = limitOf(c);
  const rows = await c.var.meter.all<Record<string, unknown>>(
    c.var.meter
      .prepare(
        `SELECT c.*, ${MARKER_DETAIL} FROM (SELECT *, ${PRIORITY} AS priority FROM marker_candidates) c
         WHERE (?2 = 'all' OR c.status = ?2) ${cursor ? 'AND (c.priority < ?4 OR (c.priority = ?4 AND c.norm_key > ?5))' : ''}
         ORDER BY c.priority DESC, c.norm_key LIMIT ?3`,
      )
      .bind(dayOf(nowSeconds()), status, limit, ...(cursor ?? [])),
  );
  const { next } = pageOf(rows, ['priority', 'norm_key'], limit);
  return json(c, { rows: rows.map(parsed), next });
});

/**
 * What a reviewer settled, for the knowledge base's own review, as
 * biocognia_markers' `tools/apply_proposals.py` reads it.
 */
internal.get('/markers.export', async (c) => {
  const rows = await c.var.meter.all<Record<string, unknown>>(
    c.var.meter.prepare(
      `SELECT c.norm_key, c.status, c.resolved_id, c.taught_as, c.reporters, c.occurrences, c.kb_version, c.notes,
         c.reviewed_by AS approved_by, c.reviewed_at AS approved_at, ${MARKER_DETAIL}
       FROM marker_candidates c WHERE c.status IN ('proposed_alias', 'proposed_new') ORDER BY c.norm_key`,
    ),
  );
  return json(c, { generated_at: nowSeconds(), proposals: rows.map(parsed) });
});

async function marker(c: C, key: string) {
  const row = await c.var.meter.first<Record<string, unknown>>(
    c.var.meter.prepare(`SELECT c.*, ${MARKER_DETAIL} FROM marker_candidates c WHERE c.norm_key = ?1`).bind(key),
  );
  return row ? parsed(row) : null;
}

internal.get('/markers/:key', async (c) => {
  const row = await marker(c, c.req.param('key'));
  return row ? json(c, row) : jsonError(c, 404, 'No such marker.');
});

internal.post('/markers/:key', async (c) => {
  const key = c.req.param('key');
  if (key.length > 80 || markerKey(key) !== key) return jsonError(c, 400, 'Not a marker key.');
  const body = await readJson(c);
  const { status, by } = body;
  if (typeof status !== 'string' || !MARKER_STATUSES.includes(status)) return jsonError(c, 400, 'Unknown status.');
  if (typeof by !== 'string' || by.trim() === '') return jsonError(c, 400, 'by must say who decided.');
  const id = body.resolved_id ?? null;
  if (id !== null && !(typeof id === 'string' && /^[0-9A-Za-z._:+-]{1,80}$/.test(id))) return jsonError(c, 400, 'Not a marker id.');
  if (status === 'proposed_alias' && id === null) return jsonError(c, 400, 'proposed_alias needs resolved_id.');
  const notes = typeof body.notes === 'string' ? body.notes.slice(0, 500) : null;
  const m = c.var.meter;
  const statements = [
    m
      .prepare(
        `UPDATE marker_candidates SET status = ?2, resolved_id = ?3, notes = COALESCE(?4, notes), reviewed_by = ?5, reviewed_at = ?6
         WHERE norm_key = ?1`,
      )
      .bind(key, status, id, notes, by.trim().slice(0, 120), nowSeconds()),
  ];
  if (status === 'blocked') {
    // Something that should never have been here: only the key stays, so that it is refused from now on.
    statements.push(
      ...['marker_spellings', 'marker_reporters', 'marker_contexts'].map((table) => m.prepare(`DELETE FROM ${table} WHERE norm_key = ?1`).bind(key)),
      m
        .prepare('UPDATE marker_candidates SET taught_as = NULL, taught_reporters = 0, suggested_id = NULL, resolved_id = NULL WHERE norm_key = ?1')
        .bind(key),
    );
  }
  const results = await m.batch(statements);
  if (!results[0]?.meta.changes) return jsonError(c, 404, 'No such marker.');
  return json(c, (await marker(c, key))!);
});

// ---------------------------------------------------------------------------

internal.post('/erase', async (c) => {
  const body = await readJson(c);
  const ids = body.install_ids;
  if (!Array.isArray(ids) || ids.length === 0 || ids.length > ERASE_MAX || !ids.every((id) => typeof id === 'string' && ID_RE.test(id))) {
    return jsonError(c, 400, `install_ids must be 1 to ${ERASE_MAX} install ids.`);
  }
  return json(c, { ok: true, ...(await eraseInstalls(c.var.meter, c.env, ids as string[], nowSeconds())) });
});
