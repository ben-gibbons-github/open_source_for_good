/**
 * The legal double check (the owner, 2026-10-25): "add a 'legal / double check' data field beside every employer (it's a
 * date). This to check that the answers have been double checked on a per-employer basis for accuracy. This isn't a
 * re-score. It's to make sure all the medals & summaries are accurate to the evidence & that if we say anything negative
 * about the employer, we attribute it to the source and don't state it ourselves ... add a field per employer (counter)
 * 'negative things we attribute to sources' and a field per employer 'severity of worst negative thing we attribute to a
 * source'. Throw an assert and refuse to launch the release server until every employer has a double check date that's
 * greater or equal to its evidence score date. Stop the release server on this issue, and make it a strong warning on dev
 * that appears in the dev UI as a hovering popover that the user can't dismiss."
 *
 * Three columns beside scraped_employer_cache.scorecard_json (the scorecard's own, like the version columns):
 *   legal_check_at             epoch ms of the double check (0: never checked, or checked for another answer)
 *   negatives_attributed       how many negative statements in the employer's summaries and medals we attribute to a source
 *   worst_negative_severity    the worst of them on LEGAL_LEVELS ('' until checked; 'none' when the count is 0)
 * The evidence score date they are compared with is the stored scorecard's `savedAtMs`: the day its answer was applied. It
 * is the date every hand answer, the version census and the layer bind to (HandAnswers.ts); a re-score from the same
 * answers keeps it, a new answer sets it, so a check stays good until a new answer arrives (a hand fix to the same answer
 * is caught by the tool's digest, python/legal_check.py status).
 *
 * The checks are recorded by python/legal_check.py in python/experiments/legal_checks/ledger.jsonl and exported to
 * data/legal_checks.json, which the server stamps into the columns (a check counts only for the answer it was made on:
 * its `savedAtMs` equals the stored one). In production (NODE_ENV=production) the server refuses to start unless every
 * stored scorecard's check date is at or after its evidence score date, and stops when a newer score arrives while it
 * runs; in dev it never stops for this (the dev API and client show a popover that cannot be dismissed). Design: legal_check.md.
 */
import { existsSync, mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { getCacheDb } from '../../database/connection.js'
import type { VersionsDb } from './ScoringVersions.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

/** The severity ladder of a negative statement, mildest first: the legal_severity levels, then `grave`, the grave table's (deaths, abuse, scams, endangering the public). */
export const LEGAL_LEVELS = ['none', 'minor', 'moderate', 'serious', 'severe', 'grave'] as const
export type LegalLevel = (typeof LEGAL_LEVELS)[number]

export const LEGAL_CHECK_COLUMN = 'legal_check_at'
export const NEGATIVES_COLUMN = 'negatives_attributed'
export const WORST_COLUMN = 'worst_negative_severity'

export const LEGAL_FIX = 'from a Claude session: python3 python/legal_check.py next, show KEY, sign KEY ... (python/legal_check.md); then python3 python/legal_check.py export'

export interface LegalCheckEntry { savedAtMs: number; checkedAtMs: number; negatives: number; worst: LegalLevel }

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const LEGAL_FILES = [path.resolve(moduleDir, '../../../data/legal_checks.json'), path.resolve(moduleDir, '../../data/legal_checks.json')]

let fileOverride: string | null | undefined
/** For tests: this file (or none: null) in place of data/legal_checks.json (undefined: the default again). */
export function setLegalChecksFileForTesting(file: string | null | undefined): void {
  fileOverride = file
}

const legalFile = (): string | undefined => (fileOverride === undefined ? LEGAL_FILES.find((f) => existsSync(f)) : fileOverride ?? undefined)

/** The exported checks by employer key, and the file's modification time (0 without one). */
export function readLegalChecks(): { entries: Map<string, LegalCheckEntry>; mtimeMs: number } {
  const file = legalFile()
  if (!file || !existsSync(file)) return { entries: new Map(), mtimeMs: 0 }
  const parsed = JSON.parse(readFileSync(file, 'utf8')) as { employers?: Record<string, Partial<LegalCheckEntry>> }
  const entries = new Map<string, LegalCheckEntry>()
  for (const [key, e] of Object.entries(parsed.employers ?? {})) {
    if (!e || !(LEGAL_LEVELS as readonly string[]).includes(String(e.worst))) continue
    entries.set(key, { savedAtMs: Number(e.savedAtMs) || 0, checkedAtMs: Number(e.checkedAtMs) || 0, negatives: Math.max(0, Number(e.negatives) || 0), worst: e.worst as LegalLevel })
  }
  return { entries, mtimeMs: statSync(file).mtimeMs }
}

function hasColumn(db: VersionsDb, column: string): boolean {
  try {
    return (db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>).some((c) => c.name === column)
  } catch {
    return false
  }
}

/** Adds the three columns to scraped_employer_cache when missing (EmployerScorecardStore's columns). */
export function ensureLegalColumns(db: VersionsDb): void {
  const table = (db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>).map((c) => c.name)
  if (table.length === 0) return
  if (!table.includes(LEGAL_CHECK_COLUMN)) db.exec(`ALTER TABLE scraped_employer_cache ADD COLUMN ${LEGAL_CHECK_COLUMN} INTEGER NOT NULL DEFAULT 0`)
  if (!table.includes(NEGATIVES_COLUMN)) db.exec(`ALTER TABLE scraped_employer_cache ADD COLUMN ${NEGATIVES_COLUMN} INTEGER NOT NULL DEFAULT 0`)
  if (!table.includes(WORST_COLUMN)) db.exec(`ALTER TABLE scraped_employer_cache ADD COLUMN ${WORST_COLUMN} TEXT NOT NULL DEFAULT ''`)
}

interface StoredLegal { key: string; name: string; savedAtMs: number; checkAt: number; negatives: number; worst: string }

function storedLegal(db: VersionsDb): StoredLegal[] {
  const has = hasColumn(db, LEGAL_CHECK_COLUMN)
  const rows = db.prepare(`SELECT employer_key, name, json_extract(scorecard_json, '$.savedAtMs') AS saved_at_ms${has ? `, ${LEGAL_CHECK_COLUMN} AS check_at, ${NEGATIVES_COLUMN} AS negatives, ${WORST_COLUMN} AS worst` : ''}
    FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ employer_key: string; name?: string; saved_at_ms: number | null; check_at?: number; negatives?: number; worst?: string }>
  const left = unloadedEmployerKeys()   // not loaded: another pipeline version (UnloadedEmployers.ts)
  return rows.filter((r) => !left.has(r.employer_key)).map((r) => ({ key: r.employer_key, name: String(r.name ?? r.employer_key), savedAtMs: Number(r.saved_at_ms) || 0, checkAt: Number(r.check_at) || 0, negatives: Number(r.negatives) || 0, worst: String(r.worst ?? '') }))
}

/** A check counts when it was made on this answer (`savedAtMs` equal) and on or after the evidence score date. */
export function checkHolds(entry: LegalCheckEntry | undefined, savedAtMs: number): boolean {
  return Boolean(entry) && entry!.savedAtMs === savedAtMs && entry!.checkedAtMs > 0 && entry!.checkedAtMs >= savedAtMs
}

/** The exported checks written into the columns of the scorecards they were made on; the others are zeroed. Returns how many rows changed. */
export function stampLegalChecks(db: VersionsDb = getCacheDb() as unknown as VersionsDb, entries: Map<string, LegalCheckEntry> = readLegalChecks().entries): number {
  ensureLegalColumns(db)
  const update = db.prepare(`UPDATE scraped_employer_cache SET ${LEGAL_CHECK_COLUMN} = ?, ${NEGATIVES_COLUMN} = ?, ${WORST_COLUMN} = ? WHERE employer_key = ?`)
  let changed = 0
  for (const row of storedLegal(db)) {
    const entry = entries.get(row.key)
    const want = checkHolds(entry, row.savedAtMs) ? entry! : null
    const checkAt = want?.checkedAtMs ?? 0
    const negatives = want?.negatives ?? 0
    const worst = want?.worst ?? ''
    if (row.checkAt === checkAt && row.negatives === negatives && row.worst === worst) continue
    update.run(checkAt, negatives, worst, row.key)
    changed += 1
  }
  return changed
}

export interface LegalReport {
  /** Stored scorecards (evidence-scored employers). */
  total: number
  /** With a check on or after their evidence score date. */
  current: number
  behind: Array<{ key: string; name: string; savedAtMs: number; checkAt: number }>
  byWorst: Record<string, number>
  negatives: number
}

/**
 * Every stored scorecard against the exported checks, in memory (no columns needed, so a read-only database works):
 * `behind` holds the employers without a check on or after their evidence score date.
 */
export function legalCheckReport(db: VersionsDb = getCacheDb() as unknown as VersionsDb, entries: Map<string, LegalCheckEntry> = readLegalChecks().entries): LegalReport {
  const behind: LegalReport['behind'] = []
  const byWorst: Record<string, number> = {}
  let current = 0
  let negatives = 0
  const rows = storedLegal(db)
  for (const row of rows) {
    const entry = entries.get(row.key)
    if (checkHolds(entry, row.savedAtMs)) {
      current += 1
      negatives += entry!.negatives
      byWorst[entry!.worst] = (byWorst[entry!.worst] ?? 0) + 1
    } else {
      behind.push({ key: row.key, name: row.name, savedAtMs: row.savedAtMs, checkAt: entry?.savedAtMs === row.savedAtMs ? entry.checkedAtMs : 0 })
    }
  }
  return { total: rows.length, current, behind, byWorst, negatives }
}

const EXAMPLES = 20
const iso = (ms: number) => (ms > 0 ? new Date(ms).toISOString().slice(0, 10) : 'never')

export function formatLegalReport(report: LegalReport): string {
  const lines = [`[LegalChecks] ${report.total} evidence-scored employers: ${report.current} double checked on or after their evidence score date, ${report.behind.length} not.`]
  if (report.current > 0) lines.push(`  checked: ${report.negatives} negative statements attributed to sources; worst by employer: ${LEGAL_LEVELS.filter((l) => report.byWorst[l]).map((l) => `${l} ${report.byWorst[l]}`).join(', ')}`)
  for (const b of report.behind.slice(0, EXAMPLES)) lines.push(`    ${b.key} (evidence scored ${iso(b.savedAtMs)}, double checked ${iso(b.checkAt)})`)
  if (report.behind.length > EXAMPLES) lines.push(`    ... ${report.behind.length - EXAMPLES} more`)
  if (report.behind.length > 0) lines.push(`  To fix: ${LEGAL_FIX}`)
  return lines.join('\n')
}

// ── The release server's gate ───────────────────────────────────────────────────────────────────────────────────────────
const isProduction = () => process.env.NODE_ENV === 'production'

export class LegalCheckError extends Error {
  constructor(public readonly report: LegalReport) {
    super(formatLegalReport(report))
    this.name = 'LegalCheckError'
  }
}

/**
 * The assert: throws a LegalCheckError when any stored scorecard lacks a double check on or after its evidence score date.
 * Stamps the columns from the exported file first. `production` forces the mode (default NODE_ENV === 'production'); the
 * dev server never calls it.
 */
export function assertLegalChecks(options: { db?: VersionsDb; entries?: Map<string, LegalCheckEntry> } = {}): LegalReport {
  const db = options.db ?? (getCacheDb() as unknown as VersionsDb)
  const entries = options.entries ?? readLegalChecks().entries
  stampLegalChecks(db, entries)
  const report = legalCheckReport(db, entries)
  if (report.behind.length > 0) throw new LegalCheckError(report)
  return report
}

/** index.ts, before the server listens: in production, the assert and on a failure the report and exit 1 (it refuses to launch). */
export function refuseLaunchWithoutLegalChecks(exit: (code: number) => never | void = (code) => process.exit(code), options: Parameters<typeof assertLegalChecks>[0] & { production?: boolean } = {}): LegalReport | null {
  if (!(options.production ?? isProduction())) return null
  try {
    const report = assertLegalChecks(options)
    console.log(`[LegalChecks] release gate: all ${report.total} evidence-scored employers have a double check on or after their evidence score date.`)
    return report
  } catch (error) {
    console.error(error instanceof LegalCheckError ? error.message : error)
    console.error('[LegalChecks] The release server does not launch (the owner, 2026-10-25: every employer needs a legal double check on or after its evidence score date).')
    exit(1)
    return null
  }
}

/**
 * EmployerScorecardStore.saveEmployerScorecard, after a save that carries a new evidence score date: on the release server
 * a newer score than the employer's double check stops the server (the owner: "Stop the release server on this issue"), as
 * the next launch would refuse it. Dev and tests: nothing.
 */
export function stopIfSavedBehindCheck(employerKey: string, savedAtMs: number, exit: (code: number) => void = (code) => process.exit(code), production = isProduction(), db?: VersionsDb): boolean {
  if (!production) return false
  try {
    const source = db ?? (getCacheDb() as unknown as VersionsDb)
    const row = source.prepare(`SELECT ${LEGAL_CHECK_COLUMN} AS c FROM scraped_employer_cache WHERE employer_key = ?`).get(employerKey) as { c?: number } | undefined
    if (Number(row?.c) >= savedAtMs && Number(row?.c) > 0) return false
  } catch {
    // Without the column the employer has no check: it is behind.
  }
  console.error(`[LegalChecks] ${employerKey} was scored (${iso(savedAtMs)}) after its legal double check: the release server stops. ${LEGAL_FIX}`)
  exit(1)
  return true
}

// ── Dev: the summary the popover shows ─────────────────────────────────────────────────────────────────────────────────
export interface LegalSummary {
  total: number
  current: number
  behind: number
  examples: string[]
  command: string
  checkedAt: string
}

let summaryCache: { at: number; fileMtime: number; value: LegalSummary } | null = null
const SUMMARY_TTL_MS = 30_000

/** Where the apply layer leaves the popover's numbers (the server only reads this file: the scan below reads every scorecard's JSON, 10-20 s). */
export function legalSummaryFile(): string {
  return path.resolve(process.cwd(), 'cache', 'legal_summary.json')
}

function computeLegalSummary(db: VersionsDb, now: number): LegalSummary {
  const { entries, mtimeMs } = readLegalChecks()
  if (summaryCache && now - summaryCache.at < SUMMARY_TTL_MS && summaryCache.fileMtime === mtimeMs) return summaryCache.value
  try {
    stampLegalChecks(db, entries)
  } catch {
    // Read-only or fresh database: the in-memory report below still holds.
  }
  const report = legalCheckReport(db, entries)
  const value: LegalSummary = {
    total: report.total, current: report.current, behind: report.behind.length,
    examples: report.behind.slice(0, 5).map((b) => b.name), command: 'python3 python/legal_check.py next', checkedAt: new Date(now).toISOString(),
  }
  summaryCache = { at: now, fileMtime: mtimeMs, value }
  return value
}

/** The apply layer's job (scoringVersionsCli apply): scans the scorecards once and writes the numbers the server then serves. */
export function writeLegalSummaryFile(db: VersionsDb = getCacheDb() as unknown as VersionsDb, now = Date.now()): LegalSummary {
  const value = computeLegalSummary(db, now)
  const file = legalSummaryFile()
  mkdirSync(path.dirname(file), { recursive: true })
  writeFileSync(`${file}.tmp`, JSON.stringify(value))
  renameSync(`${file}.tmp`, file)
  return value
}

/**
 * The dev API's answer. Called with no database (the server) it only reads the file the apply layer writes, so a request never
 * scans the scorecards: that scan froze the server for 10-20 s every 30 s while the dev client polled (2026-11-03). Called with a
 * database (the layer, tests) it computes. Dev only: the route is not registered in production.
 */
export function legalSummary(db?: VersionsDb, now = Date.now()): LegalSummary {
  if (db) return computeLegalSummary(db, now)
  try {
    return JSON.parse(readFileSync(legalSummaryFile(), 'utf8')) as LegalSummary
  } catch {
    return { total: 0, current: 0, behind: 0, examples: ['(not computed yet: `npm run scoring-versions -- apply --watch` writes this)'], command: 'python3 python/legal_check.py next', checkedAt: '' }
  }
}

export function resetLegalSummaryForTesting(): void {
  summaryCache = null
}
