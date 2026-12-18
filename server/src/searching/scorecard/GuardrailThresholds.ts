/**
 * The thresholds the dev server's start-up guardrails enforce, kept in the server's own database (table guardrail_thresholds,
 * created by database/connection.ts) instead of literals (the owner, 2026-10-26: "Store all of the thresholds the server must
 * pass on the server's database").
 *
 *   check_name  which threshold (THRESHOLD_SEEDS below: the seed list is the one place a new threshold is declared)
 *   scope       'global', or an organisation type (only the agreement checks have per-type rows)
 *   value       the number the check compares with
 *   reason      why this value (never empty; the loader refuses a row with none)
 *   set_by, set_at  who set it and when ('seed' for the seeded rows)
 *
 * Rules:
 *   - A per-type agreement row below the global agreement value MUST carry a reason AND an owner sign-off (2026-10-27, item 4): a
 *     line in agent/owner_signoffs.txt, `YYYY-MM-DD check=agreement scope=TYPE value=V <owner's words>`, with the row's check, scope,
 *     value and the date it was set (UTC). setThreshold refuses an empty reason for every row; the loader refuses a table whose rows
 *     break these rules, so a server holding one does not start. Agents never write the sign-off file (the sentinel and the
 *     pre-commit hook guard it).
 *   - Seeding is idempotent (INSERT OR IGNORE): a seeded value the owner changed is never overwritten by a start.
 *   - The loader reads the table once per process (cached); tests reset the cache with resetThresholdsForTesting().
 *   - The four impact bars are the site's own constants too (EmployerBadgeEligibility.ts, EmployerImpactCategoryStore.ts): their
 *     rows must equal those constants, or the loader refuses (a mirror, so the guardrails judge the bar the site shows).
 *
 * Set a value with `npm run scoring-versions -- threshold set CHECK SCOPE VALUE --reason "..."` and read them with
 * `threshold list`. A new value is read when the dev server next starts.
 */
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import type { DatabaseSync } from 'node:sqlite'
import { getCacheDb } from '../../database/connection.js'
import { IMPACT_BADGE_MIN_AVERAGE_SCORE, IMPACT_BADGE_MIN_IMPACT_SCORE } from '../../utils/EmployerBadgeEligibility.js'
import { IMPACT_TILE_MIN_AVERAGE_SCORE, IMPACT_TILE_MIN_IMPACT_SCORE } from '../EmployerImpactCategoryStore.js'

export const GLOBAL_SCOPE = 'global'
export const AGREEMENT_CHECK = 'agreement'
export const AGREEMENT_MIN_N_CHECK = 'agreement_min_n'
const SEEDED_BY = 'seed'

export interface ThresholdRow {
  check: string
  scope: string
  value: number
  reason: string
  setBy: string
  setAt: string
}

export interface ThresholdSeed {
  check: string
  value: number
  reason: string
  /** Where the value is also a live constant: the loader refuses a row that differs from it. */
  mirrorOf?: () => number
}

const AGREEMENT_REASON = 'the owner\'s goal (2026-10-13, restated 2026-10-26): rank agreement of 0.85 between each evidence score and its vibe grade, globally and per organisation type'

/** Every threshold the start-up guardrails read. A check that needs a new number adds it here and reads it with threshold(). */
export const THRESHOLD_SEEDS: ThresholdSeed[] = [
  { check: AGREEMENT_CHECK, value: 0.85, reason: AGREEMENT_REASON },
  { check: AGREEMENT_MIN_N_CHECK, value: 30, reason: 'agreement.py MIN_TYPE: fewer pairs give an unstable rank correlation' },
  { check: 'disk_floor_gb', value: 20, reason: 'ConfigGuardrails 29: the dev server and the scoring tools need 20 GB free on the data volume (decimal GB)' },
  { check: 'python_check_max_age_hours', value: 12, reason: 'SafetyGuardrails and ConfigGuardrails: the Python checks\' result files are stale after 12 hours' },
  { check: 'scoring_window_numerator', value: 2, reason: 'owner, 2026-10-25: no gaps in the first n * 2 / 3 positions of the scoring order (DevGuardrails guardrail 6)' },
  { check: 'scoring_window_denominator', value: 3, reason: 'owner, 2026-10-25: no gaps in the first n * 2 / 3 positions of the scoring order (DevGuardrails guardrail 6)' },
  { check: 'dashboard_max_age_hours', value: 12, reason: 'owner 2026-10-26: progress on scoring kept current on scoringDashboard.html' },
  { check: 'evidence_receipts_cutover_ms', value: 1793073893962, reason: 'owner 2026-10-26: new answers must prove their cited items were opened whole; older answers are "written before receipts" and covered by the sampling checkers (EvidenceReceipts.ts, python/evidence_gateway.py)' },
  { check: 'audit_every_n', value: 5, reason: 'owner 2026-10-26: random audits chosen by code: every Nth recorded hand answer is audited (chosen by an HMAC of its local id and key, so a writer cannot predict it; audits.py)' },
  { check: 'hold_all_error_rate', value: 0.1, reason: 'owner 2026-10-26: hold every new answer until a sample is under 10% wrong (the rolling rate of the last 50 audits, with at least 30; audits.py)' },
  { check: 'drift_mean_points', value: 3, reason: 'owner 2026-10-27: weekly drift report' },
  { check: 'sentinel_max_age_hours', value: 1, reason: 'owner 2026-10-27: the sentinel (python/sentinel.py check) runs at least hourly while agents run; a file older than this fails the dev server (SentinelGuardrail.ts)' },
  { check: 'medal_question_min_chars', value: 60, reason: 'MedalPurityGuardrails M8: every medal question\'s description is at least 60 characters, so the medal text says what is counted' },
  { check: 'medal_level_min_chars', value: 60, reason: 'MedalPurityGuardrails M8: every medal level\'s description is at least 60 characters, so the medal text says what is counted' },
  { check: 'balance_points_tolerance', value: 0.06, reason: 'MedalPurityGuardrails M-balance: the category balance points may differ from their formula by at most 0.06 (rounding of the stored points)' },
  { check: 'helped_staff_tolerance', value: 0.05, reason: 'accuracy_rules.json figures.staffTolerance (0.05): a people-helped count within 5% of its staff count is not people helped' },
  { check: 'helped_population_tolerance', value: 0.05, reason: 'accuracy_rules.json figures.populationTolerance (0.05): a people-helped count within 5% of the population its item states is not people helped' },
  { check: 'employer_name_min_chars', value: 2, reason: 'SafetyGuardrails: a new employer name an ad may carry is 2 to 120 characters' },
  { check: 'employer_name_max_chars', value: 120, reason: 'SafetyGuardrails: a new employer name an ad may carry is 2 to 120 characters' },
  { check: 'impact_badge_min_impact', value: IMPACT_BADGE_MIN_IMPACT_SCORE, reason: 'the impact badge bar (9.126.0), a mirror of EmployerBadgeEligibility.ts: the guardrails judge the bar the site shows', mirrorOf: () => IMPACT_BADGE_MIN_IMPACT_SCORE },
  { check: 'impact_badge_min_average', value: IMPACT_BADGE_MIN_AVERAGE_SCORE, reason: 'the impact badge bar (9.126.0), a mirror of EmployerBadgeEligibility.ts: the guardrails judge the bar the site shows', mirrorOf: () => IMPACT_BADGE_MIN_AVERAGE_SCORE },
  { check: 'impact_tile_min_impact', value: IMPACT_TILE_MIN_IMPACT_SCORE, reason: 'the category tile bar (9.125.0), a mirror of EmployerImpactCategoryStore.ts: the guardrails judge the bar the site shows', mirrorOf: () => IMPACT_TILE_MIN_IMPACT_SCORE },
  { check: 'impact_tile_min_average', value: IMPACT_TILE_MIN_AVERAGE_SCORE, reason: 'the category tile bar (9.125.0), a mirror of EmployerImpactCategoryStore.ts: the guardrails judge the bar the site shows', mirrorOf: () => IMPACT_TILE_MIN_AVERAGE_SCORE },
]

/** One owner sign-off (agent/owner_signoffs.txt): a lowered per-type threshold names its check, scope, value and date. */
export interface Signoff {
  date: string
  check: string
  scope: string
  value: number
  line: string
}

const SIGNOFF_LINE = /^(\d{4}-\d{2}-\d{2})\s+check=(\S+)\s+scope=(\S+)\s+value=(-?\d+(?:\.\d+)?)(?:\s|$)/

/** The sign-off lines of a file's text (comments with # and any other line are ignored). */
export function parseSignoffs(text: string): Signoff[] {
  const out: Signoff[] = []
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    if (line === '' || line.startsWith('#')) continue
    const m = SIGNOFF_LINE.exec(line)
    if (m) out.push({ date: m[1], check: m[2], scope: m[3], value: Number(m[4]), line })
  }
  return out
}

/** The owner's sign-off file: agent/owner_signoffs.txt at the repository root (JSFG_OWNER_SIGNOFFS overrides it, for tests). */
export function ownerSignoffsPath(): string {
  return process.env.JSFG_OWNER_SIGNOFFS || path.resolve(process.cwd(), '..', 'agent', 'owner_signoffs.txt')
}

/** The sign-offs on disk (none when the file is missing: then no lowered per-type row can pass). */
export function readOwnerSignoffs(file = ownerSignoffsPath()): Signoff[] {
  return existsSync(file) ? parseSignoffs(readFileSync(file, 'utf8')) : []
}

export class ThresholdError extends Error {
  constructor(public readonly problems: string[]) {
    super(`guardrail_thresholds: ${problems.join('; ')}`)
    this.name = 'ThresholdError'
  }
}

const SCOPE = /^[a-z][a-z0-9_]*$/

/** The rule itself, as a pure function over rows: the problems (empty when the rows are good). Used by the loader and the tests. */
export function thresholdProblems(rows: ThresholdRow[], seeds: ThresholdSeed[] = THRESHOLD_SEEDS, signoffs: Signoff[] = []): string[] {
  const problems: string[] = []
  const at = (row: ThresholdRow) => `${row.check} (${row.scope})`
  for (const row of rows) {
    if (!row.reason || row.reason.trim() === '') problems.push(`${at(row)} has no reason`)
    if (!Number.isFinite(row.value)) problems.push(`${at(row)} value ${row.value} is not a number`)
  }
  const find = (check: string, scope: string) => rows.find((r) => r.check === check && r.scope === scope)
  for (const seed of seeds) {
    if (!find(seed.check, GLOBAL_SCOPE)) problems.push(`${seed.check} (global) is missing: start the dev server once (it seeds the table)`)
  }
  const globalAgreement = find(AGREEMENT_CHECK, GLOBAL_SCOPE)
  for (const row of rows) {
    if (row.check !== AGREEMENT_CHECK || row.scope === GLOBAL_SCOPE || !globalAgreement) continue
    if (row.value < globalAgreement.value && (!row.reason || row.reason.trim() === '')) {
      problems.push(`${at(row)} is ${row.value}, below the global ${globalAgreement.value}, with no reason`)
    } else if (row.value < globalAgreement.value && !hasSignoff(row, signoffs)) {
      problems.push(`${at(row)} is ${row.value}, below the global ${globalAgreement.value}, with no owner sign-off: a line in agent/owner_signoffs.txt ` +
        `"${row.setAt.slice(0, 10)} check=${row.check} scope=${row.scope} value=${row.value} <the owner's words>" (2026-10-27)`)
    }
  }
  for (const seed of seeds) {
    const row = find(seed.check, GLOBAL_SCOPE)
    if (row && seed.mirrorOf && row.value !== seed.mirrorOf()) {
      problems.push(`${seed.check} is ${row.value} but the site's constant is ${seed.mirrorOf()}: set it back, or change the constant and the row together`)
    }
  }
  return problems
}

/** True when a sign-off names the row's check, scope, value and the date it was set (its set_at date, UTC). */
export function hasSignoff(row: ThresholdRow, signoffs: Signoff[]): boolean {
  const date = row.setAt.slice(0, 10)
  return signoffs.some((s) => s.check === row.check && s.scope === row.scope && s.date === date && Math.abs(s.value - row.value) < 1e-9)
}

/** Seeds the missing rows (never overwrites). A read-only connection cannot seed: the loader then reads what is there. */
export function seedThresholds(db: DatabaseSync): void {
  // The table's DDL is also in database/connection.ts (the server's own database); this keeps any connection that lacks it working.
  db.exec(`CREATE TABLE IF NOT EXISTS guardrail_thresholds (
    check_name TEXT NOT NULL, scope TEXT NOT NULL, value REAL NOT NULL,
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0), set_by TEXT NOT NULL, set_at TEXT NOT NULL, PRIMARY KEY (check_name, scope))`)
  const now = new Date().toISOString()
  const insert = db.prepare('INSERT OR IGNORE INTO guardrail_thresholds (check_name, scope, value, reason, set_by, set_at) VALUES (?, ?, ?, ?, ?, ?)')
  for (const seed of THRESHOLD_SEEDS) insert.run(seed.check, GLOBAL_SCOPE, seed.value, seed.reason, SEEDED_BY, now)
}

/** Sets one row. Refuses an empty reason (every row needs one; a per-type agreement row below the global one is the case the owner named). */
export function setThreshold(db: DatabaseSync, input: { check: string; scope: string; value: number; reason: string; setBy: string }, signoffs: Signoff[] = readOwnerSignoffs()): void {
  const reason = input.reason.trim()
  if (reason === '') throw new ThresholdError([`a reason is required to set ${input.check} (${input.scope})`])
  if (!THRESHOLD_SEEDS.some((s) => s.check === input.check)) throw new ThresholdError([`${input.check} is not a threshold the guardrails read`])
  if (input.scope !== GLOBAL_SCOPE && !SCOPE.test(input.scope)) throw new ThresholdError([`scope ${input.scope} is not 'global' or an organisation type`])
  if (!Number.isFinite(input.value)) throw new ThresholdError([`value ${input.value} is not a number`])
  if (input.check !== AGREEMENT_CHECK && input.scope !== GLOBAL_SCOPE) throw new ThresholdError([`${input.check} has only a global row`])
  const rows = readRows(db)
  const next = rows.filter((r) => !(r.check === input.check && r.scope === input.scope))
  next.push({ check: input.check, scope: input.scope, value: input.value, reason, setBy: input.setBy, setAt: new Date().toISOString() })
  const problems = thresholdProblems(next, THRESHOLD_SEEDS, signoffs)
  if (problems.length > 0) throw new ThresholdError(problems)
  db.prepare(`INSERT INTO guardrail_thresholds (check_name, scope, value, reason, set_by, set_at) VALUES (?, ?, ?, ?, ?, ?)
    ON CONFLICT(check_name, scope) DO UPDATE SET value = excluded.value, reason = excluded.reason, set_by = excluded.set_by, set_at = excluded.set_at`)
    .run(input.check, input.scope, input.value, reason, input.setBy, new Date().toISOString())
}

function readRows(db: DatabaseSync): ThresholdRow[] {
  const raw = db.prepare('SELECT check_name, scope, value, reason, set_by, set_at FROM guardrail_thresholds ORDER BY check_name, scope').all() as Array<{
    check_name: string; scope: string; value: number; reason: string; set_by: string; set_at: string
  }>
  return raw.map((r) => ({ check: r.check_name, scope: r.scope, value: Number(r.value), reason: String(r.reason ?? ''), setBy: r.set_by, setAt: r.set_at }))
}

let loaded: { rows: Map<string, ThresholdRow> } | null = null
const keyOf = (check: string, scope: string) => `${check}\u0000${scope}`

/** Reads the table once per process: seeds it when the connection can write, then refuses a table that breaks the rules. */
export function loadThresholds(db?: DatabaseSync): Map<string, ThresholdRow> {
  if (loaded) return loaded.rows
  const connection = db ?? (getCacheDb() as unknown as DatabaseSync)
  try {
    seedThresholds(connection)
  } catch {
    // A read-only connection (the report, while the server is down) reads what is there.
  }
  const rows = readRows(connection)
  const problems = thresholdProblems(rows, THRESHOLD_SEEDS, readOwnerSignoffs())
  if (problems.length > 0) throw new ThresholdError(problems)
  loaded = { rows: new Map(rows.map((r) => [keyOf(r.check, r.scope), r])) }
  return loaded.rows
}

/** One threshold's value: its scope's row, or for an agreement type with no row of its own, the global row. */
export function threshold(check: string, scope: string = GLOBAL_SCOPE): number {
  const rows = loadThresholds()
  const row = rows.get(keyOf(check, scope)) ?? (check === AGREEMENT_CHECK ? rows.get(keyOf(check, GLOBAL_SCOPE)) : undefined)
  if (!row) throw new ThresholdError([`${check} (${scope}) has no row`])
  return row.value
}

/** The python checks' result files are stale after this many milliseconds (the threshold python_check_max_age_hours). */
export function pythonCheckMaxAgeHours(): number {
  return threshold('python_check_max_age_hours')
}

/** Every row, for `threshold list` and the guardrails report (the rows as loaded). */
export function thresholdRows(db?: DatabaseSync): ThresholdRow[] {
  return readRows(db ?? (getCacheDb() as unknown as DatabaseSync))
}

export function formatThresholdRows(rows: ThresholdRow[]): string {
  const header = ['check', 'scope', 'value', 'set_by', 'set_at', 'reason']
  const lines = rows.map((r) => [r.check, r.scope, String(r.value), r.setBy, r.setAt.slice(0, 19), r.reason.slice(0, 90)].join('\t'))
  return [header.join('\t'), ...lines].join('\n')
}

/** Tests only: forget the cached table so the next read goes to the connection again. */
export function resetThresholdsForTesting(): void {
  loaded = null
}
