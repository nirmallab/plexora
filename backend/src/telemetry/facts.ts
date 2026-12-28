/**
 * The facts step: a day's batches → one install, one day.
 *
 * It runs before the rollup fold (rollup.ts), as a step of its own for two
 * reasons: the rollups ask each install-day its traffic class, which must be
 * known for the whole day first; and the two together would pass the 50
 * statements a free-plan invocation may run.
 *
 * Same rules as the fold: SQL does the work, the first slice of a day clears
 * the day's facts, a slice is a contiguous range of installs, and the slice
 * and its cursor commit together. An install's rows are all in one slice.
 *
 * `day` is the day a batch was received. An upload runs about hourly and at
 * the next start, so the end of an evening can count on the day after.
 */
import type { Meter } from './budget';
import { VECTORS } from './schema';

/** Tables the first slice of a day clears, with their keys after `day`. */
export const FACT_TABLES: Record<string, string[]> = {
  fact_install_day: ['install_id'],
  fact_feature_day: ['install_id', 'feature', 'driver', 'tool'],
  fact_flow_day: ['install_id', 'flow', 'from_step', 'to_step'],
  fact_dataset_day: ['install_id', 'shape_key'],
  fact_decision: ['install_id', 'id'],
  fact_error_day: ['install_id', 'fp'],
  fact_friction_day: ['install_id', 'feature', 'kind'],
};

const FEATURES = Object.entries(VECTORS.catalogue.features);
const QUALIFYING = JSON.stringify(FEATURES.filter(([, f]) => f.qualifies).map(([id]) => id));
const COMPLETING = JSON.stringify(FEATURES.filter(([, f]) => f.completes).map(([id]) => id));
const RUNS = JSON.stringify(FEATURES.filter(([, f]) => f.kind === 'run').map(([id]) => id));
const LEGACY = JSON.stringify(VECTORS.catalogue.legacy);

/** algorithm.decision fields, in fact_decision's order; a test checks the vectors have no other. */
export const DECISION_FIELDS = [
  'algorithm', 'algo_version', 'model_version', 'kb_version', 'subject', 'outcome', 'shift', 'direction',
  'fraction_change', 'edits', 'seconds', 'confidence', 'tier', 'signal', 'bimodality', 'saturated', 'stain', 'rank',
  'reason', 'modality', 'platform', 'bit_depth', 'channels', 'cells', 'is_3d',
];

const SLICE = 'b.day = ?1 AND b.install_id > ?2 AND b.install_id <= ?3';
const RECORDS = 'FROM batches b, json_each(b.events_json) e';
const ROWS = `${RECORDS}, json_each(e.value, '$.rows') r`;
const TYPE = (type: string) => `json_extract(e.value, '$.type') = '${type}'`;
const PROP = (name: string) => `json_extract(e.value, '$.props.${name}')`;
const DIM = (name: string) => `json_extract(r.value, '$.d.${name}')`;
const N = "json_extract(r.value, '$.n')";
/** The client-block facts store.ts appends to events_json as its last element; NULL on older rows. */
const CLIENT = (name: string) =>
  `(CASE WHEN json_extract(b.events_json, '$[#-1].type') = 'client' THEN json_extract(b.events_json, '$[#-1].${name}') END)`;

interface Statement {
  sql: string;
  /** Binds after ?1 day, ?2 lo, ?3 hi. */
  extra?: unknown[];
}

const BINS = VECTORS.run_labels.map((_, i) => `b${i}`);
const FEATURE_COUNTS = [
  'n', 'ok', 'failed', 'cancelled', 'abandoned', 'refused', 'undo', 'repeats', 'lock_shown', 'lock_clicked',
  'errors_shown', 'help', ...BINS,
];

/** One source of fact_feature_day rows; a count it does not name is 0. */
function featureStatement(
  key: { feature: string; driver: string; tool?: string },
  counts: Record<string, string>,
  from: string,
  extra?: unknown[],
): Statement {
  return {
    sql: `INSERT INTO fact_feature_day (day, install_id, feature, driver, tool, ${FEATURE_COUNTS.join(', ')})
      SELECT ?1, b.install_id, ${key.feature}, ${key.driver}, ${key.tool ?? "''"},
        ${FEATURE_COUNTS.map((name) => counts[name] ?? '0').join(', ')}
      ${from} GROUP BY 2, 3, 4, 5
      ON CONFLICT (day, install_id, feature, driver, tool) DO UPDATE SET
        ${FEATURE_COUNTS.map((name) => `${name} = ${name} + excluded.${name}`).join(', ')}`,
    extra,
  };
}

const runs = (outcome: string) => `SUM(${PROP('outcome')} = '${outcome}')`;
const friction = (kind: string) => `SUM(CASE WHEN ${DIM('kind')} = '${kind}' THEN ${N} ELSE 0 END)`;

/** The kind of a dataset, as one key. */
const SHAPE = ['modality', 'platform', 'format', 'pixels', 'channels', 'cells', 'samples', 'is_3d', 'sample_data'];
const RUN_FORMAT = PROP('bundle_formats[0]');

const STATEMENTS: Statement[] = [
  featureStatement(
    { feature: DIM('feature'), driver: `COALESCE(${DIM('driver')}, 'ui')` },
    { n: `SUM(${N})` },
    `${ROWS} WHERE ${SLICE} AND ${TYPE('feature.use')} AND ${DIM('feature')} IS NOT NULL`,
  ),
  // Clients before the catalogue: counts from the tab, so the driver is the UI.
  // They say nothing of an outcome, so a run's n is all there is.
  featureStatement(
    { feature: 'lg.value', driver: "'ui'" },
    { n: `SUM(${N})` },
    `${ROWS}, json_each(?4) lg WHERE ${SLICE} AND ${TYPE('feature.summary')} AND lg.key = ${DIM('feature')}`,
    [LEGACY],
  ),
  featureStatement(
    { feature: PROP('feature'), driver: `COALESCE(${PROP('driver')}, 'ui')`, tool: `COALESCE(${PROP('tool')}, '')` },
    {
      n: 'COUNT(*)',
      ok: runs('ok'),
      failed: runs('failed'),
      cancelled: runs('cancelled'),
      abandoned: runs('abandoned'),
      refused: runs('refused'),
      repeats: `SUM(COALESCE(${PROP('repeat')}, 0))`,
      ...Object.fromEntries(BINS.map((bin, i) => [bin, `COALESCE(SUM(${PROP('duration')} = '${VECTORS.run_labels[i]}'), 0)`])),
    },
    `${RECORDS} WHERE ${SLICE} AND ${TYPE('feature.run')} AND ${PROP('feature')} IS NOT NULL AND ${PROP('outcome')} IS NOT NULL`,
  ),
  // Friction has no driver of its own: it is what the tab saw. A run already
  // says on its own record that it was a repeat, so that is not added twice.
  featureStatement(
    { feature: DIM('feature'), driver: "'ui'" },
    {
      undo: friction('undo'),
      repeats: `SUM(CASE WHEN ${DIM('kind')} = 'repeat' AND ${DIM('feature')} NOT IN (SELECT value FROM json_each(?4)) THEN ${N} ELSE 0 END)`,
      lock_shown: friction('lock_shown'),
      lock_clicked: friction('lock_clicked'),
      errors_shown: friction('error_shown'),
      help: friction('help'),
    },
    `${ROWS} WHERE ${SLICE} AND ${TYPE('feature.friction')} AND ${DIM('feature')} IS NOT NULL`,
    [RUNS],
  ),
  {
    // Qualifying: a use, or a run the person let finish. Completed: a use, or a
    // run that ended ok; n less every other outcome says both, and is n for
    // the older counts that have no outcome.
    sql: `INSERT OR REPLACE INTO fact_install_day (day, install_id, version, install_kind, launch_mode, deployment, os,
        country, license_tier, mode, run_class, internal, sessions, batches, events, active_minutes, datasets_opened,
        own_datasets, qualifying_actions, workflows_completed, errors, crashed)
      SELECT ?1, a.install_id, l.version, l.install_kind, l.launch_mode, l.deployment, l.os, l.country, l.license_tier,
        l.mode, a.run_class, a.internal, a.sessions, a.batches, a.events, MIN(COALESCE(m.minutes, 0), 1440),
        COALESCE(p.opened, 0), COALESCE(p.own, 0), COALESCE(x.qualifying, 0), COALESCE(x.completed, 0), a.errors,
        COALESCE(p.crashed, 0)
      FROM (
        -- One interactive session makes the day a person's.
        SELECT b.install_id, SUM(b.has_session) AS sessions, COUNT(*) AS batches, SUM(b.events) AS events,
          SUM(b.errors) AS errors, MAX(COALESCE(${CLIENT('internal')}, 0)) AS internal,
          CASE MIN(CASE ${CLIENT('run_class')} WHEN 'interactive' THEN 0 WHEN 'automation' THEN 1 WHEN 'ci' THEN 2 END)
            WHEN 0 THEN 'interactive' WHEN 1 THEN 'automation' WHEN 2 THEN 'ci' END AS run_class
        FROM batches b WHERE ${SLICE} GROUP BY b.install_id
      ) a
      JOIN (
        -- With one MAX(), SQLite takes the other columns from the row that holds it: the last upload.
        SELECT b.install_id, MAX(b.received) AS received, b.version, b.install_kind, b.launch_mode, b.deployment, b.os,
          b.country, b.mode, ${CLIENT('license_tier')} AS license_tier
        FROM batches b WHERE ${SLICE} GROUP BY b.install_id
      ) l ON l.install_id = a.install_id
      LEFT JOIN (
        SELECT b.install_id, SUM(${TYPE('dataset.opened')}) AS opened,
          SUM(${TYPE('dataset.opened')} AND COALESCE(${PROP('sample_data')}, 0) = 0) AS own,
          SUM(${TYPE('session.summary')} AND COALESCE(${PROP('crashed')}, 0) = 1) AS crashed
        ${RECORDS} WHERE ${SLICE} GROUP BY b.install_id
      ) p ON p.install_id = a.install_id
      LEFT JOIN (
        SELECT b.install_id, SUM(${N}) AS minutes ${ROWS}
        WHERE ${SLICE} AND ${TYPE('app.activity')} AND json_extract(r.value, '$.k') = 'active_minutes' GROUP BY b.install_id
      ) m ON m.install_id = a.install_id
      LEFT JOIN (
        SELECT b.install_id,
          SUM(CASE WHEN b.feature IN (SELECT value FROM json_each(?4)) THEN b.n - b.refused - b.abandoned ELSE 0 END) AS qualifying,
          SUM(CASE WHEN b.feature IN (SELECT value FROM json_each(?5))
            THEN b.n - b.failed - b.cancelled - b.abandoned - b.refused ELSE 0 END) AS completed
        FROM fact_feature_day b WHERE ${SLICE} GROUP BY b.install_id
      ) x ON x.install_id = a.install_id`,
    extra: [QUALIFYING, COMPLETING],
  },
  {
    sql: `INSERT INTO fact_flow_day (day, install_id, flow, from_step, to_step, n)
      SELECT ?1, b.install_id, ${DIM('flow')}, ${DIM('from')}, ${DIM('to')}, SUM(${N})
      ${ROWS} WHERE ${SLICE} AND ${TYPE('feature.flow')} AND ${DIM('flow')} IS NOT NULL
        AND ${DIM('from')} IS NOT NULL AND ${DIM('to')} IS NOT NULL
      GROUP BY 2, 3, 4, 5`,
  },
  {
    // Older clients name neither platform nor format; the run format and the
    // image kind say the same where they are one of the known words.
    sql: `INSERT INTO fact_dataset_day (day, install_id, shape_key, ${SHAPE.join(', ')}, n)
      SELECT ?1, d.install_id, ${SHAPE.map((name) => `COALESCE(d.${name}, '')`).join(" || '|' || ")}, ${SHAPE.map((name) => `d.${name}`).join(', ')}, COUNT(*)
      FROM (
        SELECT b.install_id, ${PROP('modality')} AS modality,
          COALESCE(${PROP('platform')}, CASE WHEN ${RUN_FORMAT} IN ('xenium', 'visium', 'visium_hd') THEN ${RUN_FORMAT} END) AS platform,
          COALESCE(${PROP('format')}, CASE WHEN ${PROP('image_kind')} IN ('ome_tiff', 'dicom') THEN ${PROP('image_kind')} END) AS format,
          ${PROP('pixels')} AS pixels, ${PROP('channels_band')} AS channels, ${PROP('rows')} AS cells,
          ${PROP('samples')} AS samples, ${PROP('is_3d')} AS is_3d, ${PROP('sample_data')} AS sample_data
        ${RECORDS} WHERE ${SLICE} AND ${TYPE('dataset.opened')}
      ) d
      GROUP BY 2, 3`,
  },
  {
    sql: `INSERT INTO fact_dataset_day (day, install_id, shape_key, platform, format, n)
      SELECT ?1, d.install_id, 'import:' || d.failure || ':' || COALESCE(d.format, '') || ':' || COALESCE(d.platform, ''),
        d.platform, d.format, COUNT(*)
      FROM (
        SELECT b.install_id, ${PROP('platform')} AS platform, ${PROP('format')} AS format,
          COALESCE(NULLIF(${PROP('failure')}, 'none'), 'other') AS failure
        ${RECORDS} WHERE ${SLICE} AND ${TYPE('import.summary')}
          AND (${PROP('outcome')} = 'error' OR COALESCE(${PROP('failure')}, 'none') <> 'none')
      ) d
      GROUP BY 2, 3`,
  },
  {
    sql: `INSERT INTO fact_decision (day, install_id, id, ${DECISION_FIELDS.join(', ')})
      SELECT ?1, b.install_id, b.id || ':' || e.key, ${DECISION_FIELDS.map(PROP).join(', ')}
      ${RECORDS} WHERE ${SLICE} AND ${TYPE('algorithm.decision')}
        AND ${PROP('algorithm')} IS NOT NULL AND ${PROP('outcome')} IS NOT NULL`,
  },
  {
    sql: `INSERT INTO fact_error_day (day, install_id, fp, n)
      SELECT ?1, b.install_id, ${DIM('fp')}, SUM(${N})
      ${ROWS} WHERE ${SLICE} AND ${TYPE('error.fingerprint')} AND json_extract(r.value, '$.k') = 'n' AND ${DIM('fp')} IS NOT NULL
      GROUP BY 2, 3`,
  },
  {
    sql: `INSERT INTO fact_friction_day (day, install_id, feature, kind, n)
      SELECT ?1, b.install_id, ${DIM('feature')}, ${DIM('kind')}, SUM(${N})
      ${ROWS} WHERE ${SLICE} AND ${TYPE('feature.friction')} AND ${DIM('feature')} IS NOT NULL AND ${DIM('kind')} IS NOT NULL
      GROUP BY 2, 3, 4`,
  },
  {
    // A registry, so a day folded late or again can only move first_day back.
    sql: `INSERT INTO install_milestones (install_id, milestone, first_day, version)
      SELECT b.install_id, ${PROP('milestone')}, ?1, MIN(b.version)
      ${RECORDS} WHERE ${SLICE} AND ${TYPE('app.milestone')} AND ${PROP('milestone')} IS NOT NULL
      GROUP BY 1, 2
      ON CONFLICT (install_id, milestone) DO UPDATE SET first_day = excluded.first_day, version = excluded.version
        WHERE excluded.first_day < install_milestones.first_day`,
  },
  {
    // days_active counts a day once, never again on a re-fold (last_active_day
    // guards it), and an older day folded again changes no description.
    sql: `UPDATE installs SET
        version = COALESCE(d.version, installs.version),
        mode = COALESCE(d.mode, installs.mode),
        days_active = installs.days_active + CASE WHEN installs.last_active_day IS NULL OR installs.last_active_day < d.day THEN 1 ELSE 0 END,
        last_active_day = d.day
      FROM fact_install_day d
      WHERE d.day = ?1 AND d.install_id > ?2 AND d.install_id <= ?3 AND d.install_id = installs.install_id
        AND (installs.last_active_day IS NULL OR installs.last_active_day <= d.day)`,
  },
  {
    // After days_active: a second day, a dataset or any input ends `ephemeral`
    // for good, for the install's earlier days too.
    sql: `INSERT INTO install_traffic (install_id, run_class, internal, ephemeral, updated_day)
      SELECT f.install_id, f.run_class, f.internal,
        CASE WHEN COALESCE(i.days_active, 1) >= 2 OR f.datasets_opened > 0 OR f.active_minutes > 0
          OR f.qualifying_actions > 0 THEN 0 ELSE 1 END, ?1
      FROM fact_install_day f LEFT JOIN installs i ON i.install_id = f.install_id
      WHERE f.day = ?1 AND f.install_id > ?2 AND f.install_id <= ?3
      ON CONFLICT (install_id) DO UPDATE SET
        run_class = CASE WHEN excluded.updated_day >= install_traffic.updated_day
          THEN COALESCE(excluded.run_class, install_traffic.run_class) ELSE install_traffic.run_class END,
        internal = MAX(install_traffic.internal, excluded.internal),
        ephemeral = MIN(install_traffic.ephemeral, excluded.ephemeral),
        updated_day = MAX(install_traffic.updated_day, excluded.updated_day)`,
  },
];

export function clearFacts(meter: Meter, day: string): D1PreparedStatement[] {
  return Object.keys(FACT_TABLES).map((table) => meter.prepare(`DELETE FROM ${table} WHERE day = ?1`).bind(day));
}

export function factStatements(meter: Meter, day: string, lo: string, hi: string): D1PreparedStatement[] {
  return STATEMENTS.map(({ sql, extra }) => meter.prepare(sql).bind(day, lo, hi, ...(extra ?? [])));
}
