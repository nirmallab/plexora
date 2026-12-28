/**
 * POST /v1/telemetry/markers: marker names the knowledge base does not know,
 * so that aliases it is missing can be found and added.
 *
 * The one free text this service takes, and the reason for every rule here:
 *
 *   - The install token only shows that an installation is asking. Its id is
 *     used for the day's limit and for the reporter hash, and goes into no row
 *     of the marker tables and no log line.
 *   - The reporter is an HMAC over the install id *and* the marker's key, so
 *     one install has a different reporter for every key: the rows can count
 *     how many installs met a name and cannot be joined to say which names one
 *     install met. A reporter row carries the month, not the day.
 *   - The client cleans names before it sends them, and this checks them again:
 *     a name shaped like a date, an address, a path, a URL or an identifier is
 *     dropped and only counted.
 *   - The key is worked out here from the name. The client's key, which leaves
 *     out a cycle number and a dye, is taken only when it is a part of that one,
 *     so it cannot carry anything the name does not.
 */
import { Hono } from 'hono';

import { dayOf, type Env, ipPepper, knob, markersKey, nowSeconds, secondsToMidnight } from '../env';
import { type AppEnv, NO_STORE } from '../http';
import { addPending, budgetStatement, configFor, currentState, forceStop, isQuotaError, noteCounters, retryAfterMidnight } from './budget';
import { SCHEMA_VERSION, VECTORS } from './schema';
import { BodyTooLarge, readBody } from './store';
import { bearer, hmacHex, verifyToken } from './tokens';

export const MAX_NAMES = 64;
const MAX_NAME = 40;
const MAX_BYTES = 32768;

const PRODUCTS = new Set(['plexora', 'scimappro']);
const STATUSES = new Set(['unresolved', 'ambiguous', 'taught']);
const VERSION_RE = /^[0-9A-Za-z.+_-]{1,48}$/;
const TAUGHT_RE = /^m:[0-9A-Za-z._:-]{1,64}$/;
const MODALITIES = new Set((VECTORS.events['dataset.opened']?.props?.modality?.v ?? []) as string[]);

// ---------------------------------------------------------------------------
// Names
// ---------------------------------------------------------------------------

/** Latin and Greek letters, digits, space and the punctuation marker names use. */
const ALLOWED = /^[\p{Script=Latin}\p{Script=Greek}0-9 \-_/.,+()[\]#:'&*]+$/u;
const MONTH = '(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|august|september|october|november|december)';
/** Shapes that are never a marker. */
const REFUSED: RegExp[] = [
  /\d{6}/, // an identifier, or a date with nothing between its parts
  /(?<!\d)\d{1,4}[-/._ ,]\d{1,2}[-/._ ,]\d{1,4}(?!\d)/, // a date in numbers
  new RegExp(`\\d[-/._ ,]?${MONTH}[-/._ ,]?\\d`, 'i'), // 12 Jan 2026
  new RegExp(`(?<![a-z])${MONTH}[-/._ ,]?\\d{1,2}[-/._ ,]+\\d{2,4}`, 'i'), // Jan 12, 2026
  /\d{1,3}(?:\.\d{1,3}){3}/, // an IP address
  /(?:[0-9a-f]{2}:){3}/i, // a hardware address
  /:\/\/|(?<![a-z0-9])www\./i, // a URL
  /[a-z0-9-]\.(?:com|org|net|edu|gov|io|ai|de|uk|fr|ch|eu|us|co)(?![a-z0-9])/i, // a host name
  /^[~./]|\/\/|^[a-z]:\//i, // the start of a path
  /\.(?:tiff?|ome|csv|tsv|txt|h5ad|h5|zarr|parquet|xlsx?|json|svs|ndpi|czi|lif|dcm|png|jpe?g|qptiff|mcd|fcs|zip|gz)(?![a-z0-9])/i, // a file
  /(?<![a-z])(?:patient|mrn|dob|birth)(?![a-z])/i, // a record, not a marker
];

/** Two or more slashes are a list of short alternatives (HLA-A/B/C) or a path. */
function looksLikePath(name: string): boolean {
  const parts = name.split('/');
  return parts.length > 2 && parts.slice(1).some((part) => part.trim().length > 3);
}

/** biocognia_markers `marker_key`: lower case, letters and digits only. */
export function markerKey(name: string): string {
  return name.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{Nd}]/gu, '');
}

/**
 * The key a name is filed under: the client's, which is the marker's part of
 * `03_ZNF831_AF488` alone, when it stands in the name's own key; else that key.
 */
export function filedUnder(name: string, sent: unknown): string {
  const whole = markerKey(name);
  return typeof sent === 'string' && sent.length > 1 && markerKey(sent) === sent && /\p{L}/u.test(sent) && whole.includes(sent) ? sent : whole;
}

/** The name as it may be stored, or null when it may not. */
export function cleanName(value: unknown): string | null {
  if (typeof value !== 'string' || value.length > 200) return null;
  const name = value.normalize('NFKC').replace(/\s+/g, ' ').trim();
  if (name.length === 0 || name.length > MAX_NAME || !ALLOWED.test(name)) return null;
  if (REFUSED.some((shape) => shape.test(name)) || looksLikePath(name)) return null;
  // Six digits spread by punctuation (123-456) are still six digits in a row in the key.
  const key = markerKey(name);
  return key.length === 0 || /\d{6}/.test(key) ? null : name;
}

/** Column names that are no marker; only a hint for whoever reviews. */
const TECHNICAL = /^(?:blank|empty|unused|none|na|background|autofluorescence|af|bg|dummy|filler)\d*$|^(?:channel|ch|cycle|cy|filter|laser|exposure|unnamed)\d+$/;

export interface MarkerRow {
  key: string;
  name: string;
  status: string;
  taught: string | null;
  reporter: string;
  technical: number;
}

export async function markerRows(names: unknown[], installId: string, secret: string): Promise<{ rows: MarkerRow[]; dropped: number }> {
  const byKey = new Map<string, Omit<MarkerRow, 'reporter'>>();
  let dropped = 0;
  for (const entry of names) {
    const item = entry !== null && typeof entry === 'object' ? (entry as Record<string, unknown>) : {};
    const name = cleanName(item.name);
    if (name === null || !STATUSES.has(item.status as string)) {
      dropped += 1;
      continue;
    }
    const key = filedUnder(name, item.key);
    const taught = item.status === 'taught' && typeof item.taught_as === 'string' && TAUGHT_RE.test(item.taught_as) ? item.taught_as : null;
    // One row per key in a request; what the person taught is worth more than that it was unknown.
    if (byKey.has(key) && !taught) continue;
    byKey.set(key, { key, name, status: item.status as string, taught, technical: Number(TECHNICAL.test(key)) });
  }
  const rows = await Promise.all(
    [...byKey.values()].map(async (row) => ({ ...row, reporter: (await hmacHex(secret, `${installId}|${row.key}`)).slice(0, 32) })),
  );
  return { rows, dropped };
}

// ---------------------------------------------------------------------------
// The write
// ---------------------------------------------------------------------------

/** The request's rows as a table `v`; a blocked or technical key takes no more reports. */
const ROWS = `(SELECT json_extract(value, '$.key') AS norm_key, json_extract(value, '$.name') AS name,
    json_extract(value, '$.status') AS status, json_extract(value, '$.taught') AS taught,
    json_extract(value, '$.reporter') AS reporter, json_extract(value, '$.technical') AS technical
  FROM json_each(?1)) v
  WHERE NOT EXISTS (SELECT 1 FROM marker_candidates c WHERE c.norm_key = v.norm_key AND c.status IN ('blocked', 'technical'))`;

/** Candidates last: their counts are read back from the reporters. */
export function markerStatements(
  db: D1Database,
  rows: MarkerRow[],
  context: { day: string; product: string; modality: string; kb: string | null; resolver: string | null },
): D1PreparedStatement[] {
  const json = JSON.stringify(rows);
  return [
    db
      .prepare(
        `INSERT INTO marker_reporters (norm_key, reporter, first_month, taught_as)
         SELECT v.norm_key, v.reporter, ?2, v.taught FROM ${ROWS}
         ON CONFLICT (norm_key, reporter) DO UPDATE SET taught_as = COALESCE(excluded.taught_as, marker_reporters.taught_as)`,
      )
      .bind(json, context.day.slice(0, 7)),
    db
      .prepare(
        `INSERT INTO marker_spellings (norm_key, spelling, n) SELECT v.norm_key, v.name, 1 FROM ${ROWS}
         ON CONFLICT (norm_key, spelling) DO UPDATE SET n = n + 1`,
      )
      .bind(json),
    db
      .prepare(
        `INSERT INTO marker_contexts (norm_key, product, modality, n) SELECT v.norm_key, ?2, ?3, 1 FROM ${ROWS}
         ON CONFLICT (norm_key, product, modality) DO UPDATE SET n = n + 1`,
      )
      .bind(json, context.product, context.modality),
    db
      .prepare(
        `INSERT INTO marker_candidates (norm_key, first_seen, last_seen, reporters, occurrences, ambiguous, taught_as,
           taught_reporters, kb_version, resolver_version, suggested_why)
         SELECT v.norm_key, ?2, ?2,
           (SELECT COUNT(*) FROM marker_reporters r WHERE r.norm_key = v.norm_key), 1, v.status = 'ambiguous',
           (SELECT r.taught_as FROM marker_reporters r WHERE r.norm_key = v.norm_key AND r.taught_as IS NOT NULL
              GROUP BY r.taught_as ORDER BY COUNT(*) DESC, r.taught_as LIMIT 1),
           (SELECT COUNT(r.taught_as) FROM marker_reporters r WHERE r.norm_key = v.norm_key),
           ?3, ?4, CASE WHEN v.technical THEN 'technical' END
         FROM ${ROWS}
         ON CONFLICT (norm_key) DO UPDATE SET last_seen = excluded.last_seen, reporters = excluded.reporters,
           occurrences = occurrences + 1, ambiguous = MAX(ambiguous, excluded.ambiguous), taught_as = excluded.taught_as,
           taught_reporters = excluded.taught_reporters, kb_version = COALESCE(excluded.kb_version, kb_version),
           resolver_version = COALESCE(excluded.resolver_version, resolver_version)`,
      )
      .bind(json, context.day, context.kb, context.resolver),
  ];
}

// ---------------------------------------------------------------------------
// The route
// ---------------------------------------------------------------------------

export const markers = new Hono<AppEnv>();

function reply(body: Record<string, unknown>, status: 202 | 400 | 401 | 413 | 415 | 429 | 503, retryAfter?: number) {
  return Response.json(body, { status, headers: { ...NO_STORE, ...(retryAfter ? { 'Retry-After': String(retryAfter) } : {}) } });
}

/** Counts this request against the address's and the install's day; false when either is full. */
async function underLimit(env: Env, pepper: string, day: string, address: string, installId: string): Promise<boolean> {
  // Bound to the day like the registration quota's, and to the word `markers`.
  const key = async (kind: string, value: string) => `markers:${(await hmacHex(pepper, `markers|${day}|${kind}|${value}`)).slice(0, 32)}`;
  const count = (k: string, limit: number) =>
    env.TELEMETRY_DB.prepare(
      `INSERT INTO register_quota (ip_hash, day, n) VALUES (?1, ?2, 1)
       ON CONFLICT(ip_hash, day) DO UPDATE SET n = n + 1 WHERE n < ?3 RETURNING n`,
    ).bind(k, day, limit);
  const results = await env.TELEMETRY_DB.batch([
    count(await key('address', address), knob(env, 'MARKERS_PER_ADDRESS_PER_DAY')),
    count(await key('install', installId), knob(env, 'MARKERS_PER_INSTALL_PER_DAY')),
  ]);
  for (const result of results) addPending('d1_rows_written', result.meta.rows_written ?? 0);
  // No row back: that window was already full.
  return results.every((result) => (result.results?.length ?? 0) > 0);
}

markers.post('/', async (c) => {
  const env = c.env;
  const now = nowSeconds();
  const token = await verifyToken(env, bearer(c.req.header('Authorization')), now);
  if (!token) return reply({ error: 'A valid install token is required.' }, 401);
  if (!(c.req.header('Content-Type') ?? '').toLowerCase().startsWith('application/json')) {
    return reply({ error: 'Content-Type must be application/json.' }, 415);
  }
  if (Number(c.req.header('Content-Length') ?? '0') > MAX_BYTES) return reply({ error: 'Body too large.' }, 413);

  const secret = markersKey(env);
  const pepper = ipPepper(env);
  if (!secret || !pepper) {
    console.error('markers refused: MARKERS_HMAC_KEY or IP_HASH_KEY is not set');
    return reply({ error: 'Marker names are not accepted right now.' }, 503, 86400);
  }
  // The least urgent thing this service takes: the first to wait when the day's budget runs low.
  const state = await currentState(env, now);
  if (state === 'reduce' || state === 'critical' || state === 'stop') {
    return reply({ error: 'Marker names are not accepted right now.' }, 503, retryAfterMidnight(now));
  }

  let body: Record<string, unknown>;
  try {
    const parsed: unknown = JSON.parse(new TextDecoder().decode(await readBody(c.req.raw, MAX_BYTES, MAX_BYTES)));
    if (parsed === null || typeof parsed !== 'object' || Array.isArray(parsed)) return reply({ error: 'Expected a JSON object.' }, 400);
    body = parsed as Record<string, unknown>;
  } catch (error) {
    return error instanceof BodyTooLarge ? reply({ error: 'Body too large.' }, 413) : reply({ error: 'Could not read the body.' }, 400);
  }
  if (body.schema !== SCHEMA_VERSION) return reply({ error: `Expected schema ${SCHEMA_VERSION}.` }, 400);
  if (!PRODUCTS.has(body.product as string)) return reply({ error: 'Unknown product.' }, 400);
  if (!Array.isArray(body.names) || body.names.length > MAX_NAMES) return reply({ error: `names must be a list of at most ${MAX_NAMES}.` }, 400);

  // A ceiling or a pause set for every version holds here too: names belong to `standard`.
  const config = await configFor(env, state, null, now, null);
  if (config.level_max !== 'standard' || config.disabled_until > now) return reply({ accepted: 0, dropped: body.names.length }, 202);

  const { rows, dropped } = await markerRows(body.names, token.payload.tid, secret);
  const version = (value: unknown) => (typeof value === 'string' && VERSION_RE.test(value) ? value : null);
  const day = dayOf(now);
  try {
    if (!(await underLimit(env, pepper, day, c.req.header('CF-Connecting-IP') ?? 'none', token.payload.tid))) {
      return reply({ error: 'Too many marker reports today.' }, 429, secondsToMidnight(now));
    }
    if (rows.length > 0) {
      const results = await env.TELEMETRY_DB.batch([
        ...markerStatements(env.TELEMETRY_DB, rows, {
          day,
          product: body.product as string,
          modality: MODALITIES.has(body.modality as string) ? (body.modality as string) : '',
          kb: version(body.kb_version),
          resolver: version(body.resolver_version),
        }),
        budgetStatement(env, day, { d1_rows_written: rows.length * 4 + 1 }),
      ]);
      noteCounters(env, day, results[results.length - 1]?.results?.[0] as never, now);
    }
  } catch (error) {
    if (isQuotaError(error)) forceStop(now);
    return reply({ error: 'Could not store the names.' }, 503, 3600);
  }
  return reply({ accepted: rows.length, dropped }, 202);
});
