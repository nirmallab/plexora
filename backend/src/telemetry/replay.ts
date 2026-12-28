/**
 * Replay: bringing a past day's raw batches back so its facts and rollups can
 * be folded again.
 *
 * `replay_queue` holds the days. For each, three steps run in order through the
 * ordinary maintenance_log: `replay` puts the archived lines back in `batches`
 * (a day whose rows are still there needs nothing), `facts` and `fold` then
 * clear and refill the day. The queue row goes when the fold is done, and only
 * then may purge_batches take the rows away again.
 *
 * Nothing is cleared before there is something to fold from: a day with
 * neither rows nor an archive leaves the queue with its facts untouched.
 */
import { gunzipSync } from 'node:zlib';

import { knob } from '../env';
import type { Meter } from './budget';
import { type ArchiveRow, dailyKey, type Part } from './archive';
import type { StepContext, StepOutcome } from './cron';
import { type CleanEvent, errorCount } from './schema';
import { eventsJsonOf } from './store';

/** What buildLine (store.ts) wrote; older lines lack some of it. */
interface Line {
  day: string;
  received: number;
  install_id: string;
  session_id: string | null;
  id: string;
  country: string | null;
  priority_max: number;
  client: Record<string, unknown>;
  events: CleanEvent[];
}

interface Cursor {
  part: number;
  line: number;
}

const COLUMNS = [
  'day', 'install_id', 'id', 'received', 'session_id', 'version', 'python', 'os', 'arch', 'launch_mode', 'deployment',
  'scheduler', 'install_kind', 'mode', 'country', 'events', 'errors', 'bytes', 'priority_max', 'has_session', 'events_json',
];

function rowOf(line: Line, day: string, bytes: number): Record<string, unknown> {
  const c = line.client ?? {};
  return {
    day,
    install_id: line.install_id,
    id: line.id,
    received: line.received,
    session_id: line.session_id ?? null,
    version: c.plexora_version ?? null,
    python: c.python ?? null,
    os: c.os ?? null,
    arch: c.arch ?? null,
    launch_mode: c.launch_mode ?? null,
    deployment: c.deployment ?? null,
    scheduler: c.scheduler ?? null,
    install_kind: c.install_kind ?? null,
    mode: c.mode ?? null,
    country: line.country ?? null,
    events: line.events.length,
    errors: errorCount(line.events),
    bytes,
    priority_max: line.priority_max ?? 0,
    has_session: Number(line.events.some((event) => event.type === 'session.summary')),
    events_json: eventsJsonOf(line.events, c),
  };
}

/** Leaves the queue: there is nothing to fold this day from. */
function dequeue(ctx: StepContext) {
  return ctx.meter.prepare('DELETE FROM replay_queue WHERE day = ?1').bind(ctx.row.day);
}

/** Now that the rows are there, the day's facts and rollups start over. */
function refold(ctx: StepContext) {
  return ctx.meter
    .prepare(
      `UPDATE maintenance_log SET state = 'pending', cursor = NULL, attempts = 0
       WHERE day = ?1 AND step IN ('facts', 'fold')`,
    )
    .bind(ctx.row.day);
}

export async function replaySlice(ctx: StepContext): Promise<StepOutcome> {
  const day = ctx.row.day;
  const cursor: Cursor = ctx.row.cursor ? (JSON.parse(ctx.row.cursor) as Cursor) : { part: 0, line: 0 };

  const archive = await ctx.meter.first<ArchiveRow>(
    ctx.meter.prepare('SELECT * FROM archives WHERE key = ?1 AND deleted_at IS NULL').bind(dailyKey(day)),
  );
  if (!ctx.row.cursor) {
    const held = await ctx.meter.first<{ n: number }>(
      ctx.meter.prepare('SELECT COUNT(*) AS n FROM batches WHERE day = ?1').bind(day),
    );
    const n = held?.n ?? 0;
    // All of the day is still here. Fewer rows than were archived means a purge
    // had begun, or an earlier replay broke off: the archive fills the gaps.
    if (n > 0 && n >= (archive?.records ?? 0)) return { state: 'done', cursor: null, statements: [refold(ctx)] };
  }
  if (!archive) {
    return { state: 'skipped', cursor: null, error: 'no raw batches and no archive: the day stands as it was', statements: [dequeue(ctx), skipFold(ctx)] };
  }
  const parts = JSON.parse(archive.parts_json) as Part[];
  const part = parts[cursor.part];
  if (!part) return { state: 'done', cursor: null, statements: [refold(ctx)] };
  const object = await ctx.env.ARCHIVES.get(part.key);
  ctx.meter.r2Gets += 1;
  if (!object) {
    return { state: 'failed', cursor: null, error: `missing ${part.key}`, statements: [dequeue(ctx), skipFold(ctx)] };
  }

  // Many gzip members in one object; zlib reads them all, where the runtime's
  // DecompressionStream stops after the first.
  const text = gunzipSync(new Uint8Array(await object.arrayBuffer())).toString('utf8');
  const lines = text.split('\n').filter(Boolean);
  const maxRows = knob(ctx.env, 'REPLAY_SLICE_ROWS');
  const maxBytes = knob(ctx.env, 'REPLAY_SLICE_BYTES');
  const rows: string[] = [];
  let bytes = 0;
  let next = cursor.line;
  while (next < lines.length && rows.length < maxRows) {
    const line = lines[next]!;
    if (rows.length > 0 && bytes + line.length > maxBytes) break;
    rows.push(JSON.stringify(rowOf(JSON.parse(line) as Line, day, line.length)));
    bytes += line.length;
    next += 1;
  }

  // An install erased since keeps its older lines in the archive until that
  // expires; they do not come back from here.
  const insert = ctx.meter
    .prepare(
      `INSERT OR IGNORE INTO batches (${COLUMNS.join(', ')}, events_gz)
       SELECT ${COLUMNS.map((name) => `json_extract(v.value, '$.${name}')`).join(', ')}, ''
       FROM json_each(?1) v LEFT JOIN installs i ON i.install_id = json_extract(v.value, '$.install_id')
       WHERE i.erased_at IS NULL OR json_extract(v.value, '$.received') > i.erased_at`,
    )
    .bind(`[${rows.join(',')}]`);
  const at: Cursor = next < lines.length ? { part: cursor.part, line: next } : { part: cursor.part + 1, line: 0 };
  if (at.part >= parts.length) return { state: 'done', cursor: null, statements: [insert, refold(ctx)] };
  return { state: 'running', cursor: JSON.stringify(at), statements: [insert] };
}

/** Undoes the queueing of the day's folds: finished ones are finished again, new ones are skipped. */
function skipFold(ctx: StepContext) {
  return ctx.meter
    .prepare(
      `UPDATE maintenance_log SET state = CASE WHEN finished IS NULL THEN 'skipped' ELSE 'done' END
       WHERE day = ?1 AND step IN ('facts', 'fold') AND state = 'pending'`,
    )
    .bind(ctx.row.day);
}

/**
 * Queues every day of a range that can be folded again: one with raw rows or an
 * archive. With `version`, only the days that version was seen on.
 */
export async function queueReplay(meter: Meter, from: string, to: string, now: number, version: string | null = null): Promise<number> {
  const result = await meter.run(
    meter
      .prepare(
        `INSERT OR IGNORE INTO replay_queue (day, requested)
         SELECT d.day, ?3 FROM (
           SELECT period AS day FROM archives WHERE kind = 'daily' AND deleted_at IS NULL AND period >= ?1 AND period <= ?2
           UNION SELECT DISTINCT day FROM batches WHERE day >= ?1 AND day <= ?2
         ) d
         WHERE ?4 IS NULL OR EXISTS (SELECT 1 FROM fact_install_day f WHERE f.day = d.day AND f.version = ?4)`,
      )
      .bind(from, to, now, version),
  );
  return result.meta.changes ?? 0;
}
