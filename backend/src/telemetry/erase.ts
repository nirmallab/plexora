/**
 * Erasing installations: their detail rows go, and what stays in `installs` is
 * an id that says it was erased. Used by the console, by the platform when an
 * account asks for it, and by a replay, which skips an erased install's older
 * lines in the archives.
 *
 * Marker reports are not here because nothing connects one to an install.
 * Rollups are not here because they name none.
 */
import { addDays, dayOf, type Env, knob } from '../env';
import type { Meter } from './budget';
import { FACT_TABLES } from './facts';

/** Installs one call may erase. */
export const ERASE_MAX = 200;

export const IDENTITY_NULLS = `version = NULL, python = NULL, os = NULL, arch = NULL, launch_mode = NULL, deployment = NULL,
  scheduler = NULL, install_kind = NULL, mode = NULL, country = NULL, machine_id_hash = NULL, license_id = NULL,
  license_tier = NULL`;

export async function eraseInstalls(meter: Meter, env: Env, ids: string[], now: number) {
  const today = dayOf(now);
  const json = JSON.stringify(ids.slice(0, ERASE_MAX));
  // Every one of these keys starts with the day, so the days are listed for
  // point ranges on (day, install); a bare install_id would scan the table.
  const days = (keep: number) => JSON.stringify(Array.from({ length: keep + 6 }, (_, back) => addDays(today, -back)));
  const perDay = (table: string, keep: number) =>
    meter
      .prepare(
        `DELETE FROM ${table} WHERE day IN (SELECT value FROM json_each(?1)) AND install_id IN (SELECT value FROM json_each(?2))`,
      )
      .bind(days(keep), json);
  const byInstall = (table: string) =>
    meter.prepare(`DELETE FROM ${table} WHERE install_id IN (SELECT value FROM json_each(?1))`).bind(json);
  const facts = Object.keys(FACT_TABLES);
  const results = await meter.batch([
    perDay('batches', knob(env, 'BATCH_RETENTION_HARD_DAYS')),
    perDay('daily_installs', knob(env, 'DAILY_INSTALLS_RETENTION_DAYS')),
    ...facts.map((table) => perDay(table, knob(env, 'FACT_RETENTION_DAYS'))),
    byInstall('install_milestones'),
    byInstall('install_traffic'),
    meter
      .prepare(`UPDATE installs SET erased_at = ?2, ${IDENTITY_NULLS} WHERE install_id IN (SELECT value FROM json_each(?1))`)
      .bind(json, now),
  ]);
  const changes = results.map((result) => result.meta.changes ?? 0);
  return {
    batches: changes[0] ?? 0,
    daily_installs: changes[1] ?? 0,
    facts: changes.slice(2, 2 + facts.length).reduce((sum, n) => sum + n, 0),
    milestones: changes[2 + facts.length] ?? 0,
    installs: changes[changes.length - 1] ?? 0,
  };
}
