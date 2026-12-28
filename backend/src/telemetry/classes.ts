/**
 * The traffic class: which activity is a user's and which is not.
 *
 * The client supplies facts (its version, how it was installed, whether a
 * script drove it, whether the machine carries BioCognia's internal marker)
 * and the class is decided here, strongest evidence first:
 *
 *   internal     the machine is BioCognia's: it said so on any day, or staff
 *                marked it on its page
 *   development  a source checkout, or a version that was never released
 *   automation   a script or a CI job drove it
 *   ephemeral    seen on one day only, with no dataset opened and no input
 *   customer     everything else
 *
 * `customer` here means a released build in real use. Whether an account holds
 * it is the platform's to say: this service knows installs, not people. The
 * platform puts account evidence before all of these.
 *
 * Facts are stored and the class is worked out when they are read, so naming
 * a release or finding an internal machine corrects history. The per-day
 * rollups have no install to look up, so they carry the class as it was known
 * when the day was folded.
 *
 * Every count on the console goes through `classClause`, whose default is
 * `customer`; test/routes/classes.test.ts runs each page and refuses a
 * statement over a fact or rollup table without it.
 */
export const CLASSES = ['customer', 'ephemeral', 'internal', 'development', 'automation'] as const;
export type TrafficClass = (typeof CLASSES)[number];
/** What the console can be asked for: one class, or all of them together. */
export type ClassFilter = TrafficClass | 'all';

export const CLASS_LABELS: Record<ClassFilter, string> = {
  customer: 'Released builds in use',
  ephemeral: 'Ephemeral',
  internal: 'BioCognia machines',
  development: 'Development',
  automation: 'Automation and CI',
  all: 'All classes',
};

export function parseClass(value: string | undefined): ClassFilter {
  return value === 'all' || (CLASSES as readonly string[]).includes(value ?? '') ? (value as ClassFilter) : 'customer';
}

export interface TrafficFacts {
  version: string | null;
  install_kind: string | null;
  run_class: string | null;
  internal: boolean;
  ephemeral: boolean;
}

/** `released` only for a released version that is not a source checkout. */
export function buildClass(facts: Pick<TrafficFacts, 'version' | 'install_kind'>, releases: ReadonlySet<string>) {
  const { version, install_kind: kind } = facts;
  if (kind === 'editable' || !version || version.includes('.dev') || version.includes('+')) return 'development';
  return releases.has(version) ? 'released' : 'development';
}

/** The rule in TypeScript; CLASS_SQL is the same rule, and a test holds them together. */
export function classify(facts: TrafficFacts, releases: ReadonlySet<string>): TrafficClass {
  if (facts.internal) return 'internal';
  if (buildClass(facts, releases) === 'development') return 'development';
  if (facts.run_class !== null && facts.run_class !== 'interactive') return 'automation';
  return facts.ephemeral ? 'ephemeral' : 'customer';
}

// ---------------------------------------------------------------------------
// The same rule in SQL
// ---------------------------------------------------------------------------

/** `f` is a row with `version` and `install_kind` (fact_install_day, installs). */
export const buildClassSql = (f = 'f') => `(CASE WHEN ${f}.install_kind = 'editable' OR ${f}.version IS NULL
    OR instr(${f}.version, '.dev') > 0 OR instr(${f}.version, '+') > 0
    OR NOT EXISTS (SELECT 1 FROM releases rel WHERE rel.version = ${f}.version)
  THEN 'development' ELSE 'released' END)`;

/** Install-days with what is known of the install across days: `f` and `t`. */
export const INSTALL_DAYS = 'fact_install_day f LEFT JOIN install_traffic t ON t.install_id = f.install_id';

export const INTERNAL_SQL = 'MAX(f.internal, COALESCE(t.internal, 0), COALESCE(t.marked, 0))';
/** An install no fold has judged yet has shown nothing, which is ephemeral. */
export const EPHEMERAL_SQL = 'COALESCE(t.ephemeral, 1)';

/** The class of an install-day, over INSTALL_DAYS. */
export const CLASS_SQL = `(CASE WHEN ${INTERNAL_SQL} = 1 THEN 'internal'
  WHEN ${buildClassSql('f')} = 'development' THEN 'development'
  WHEN COALESCE(f.run_class, 'interactive') <> 'interactive' THEN 'automation'
  WHEN ${EPHEMERAL_SQL} = 1 THEN 'ephemeral' ELSE 'customer' END)`;

/**
 * The predicate every console count carries. `expr` is CLASS_SQL over
 * install-days, or a rollup's own `class` column. `all` keeps the comparison,
 * so a statement that forgot the clause can be told from one asked for
 * everything.
 */
export function classClause(filter: ClassFilter, bind: number, expr: string = CLASS_SQL): { sql: string; binds: unknown[] } {
  return { sql: `AND (?${bind} = 'all' OR ${expr} = ?${bind})`, binds: [filter] };
}
