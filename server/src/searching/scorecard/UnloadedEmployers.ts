/**
 * Employers scored with an out-of-date pipeline version are not loaded (the owner, 2026-11-02: "for the server launch warning
 * ... all employers scored with an out of date pipeline version, the server just doesn't load the scores or summaries for that
 * employer, so it's as if that employer was never scored").
 *
 * In dev mode (NODE_ENV not production) an employer whose stored scorecard is on a pipeline version other than the current one
 * (ScoringVersions.answerPipelineVersion against pipeline_version.json) reads as unscored everywhere the server reads employers:
 * the employer rows (rows.ts: summaries, scores, prompt version blank), the scorecards (EmployerScorecardStore: none) and the
 * AI facts. Nothing is deleted or rewritten: the server never records to the employer database (employerWriteGuard.ts), so
 * the stored answer stays for the pipeline, and it loads again once its answer is re-scored on the current version. The
 * start-up version check no longer stops the server on these employers; it reports how many are left out.
 *
 * Computed once per process (the server can't change versions; the CLIs and the pipeline do, with the server down).
 */
import { mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { rubricGradeKeys, rubricGradeOf } from './RubricGrades.js'
import { answerPipelineVersion, appliedItemsByKey, comparableVersion, currentVersions, PIPELINE_COLUMN, type VersionsDb } from './ScoringVersions.js'

let unloaded: Set<string> | null = null
const EMPTY: ReadonlySet<string> = new Set()

const isProduction = () => process.env.NODE_ENV === 'production'

/** The file the apply layer writes (like legal_summary.json): the server reads it and never scans the scorecards itself. */
export function unloadedFile(): string {
  return path.resolve(process.cwd(), 'cache', 'unloaded_employers.json')
}

const FILE_CHECK_MS = 5_000
let fileMtimeMs = 0
let fileCheckedAt = 0

/**
 * 2026-11-04: the left-out employers from the layer's file, or null when there is none for the current pipeline version. The
 * full computation reads every scorecard (50-60 s on a busy database) and froze the server's first request after a start; the
 * layer computes it after each pass and the server only reads ~1 MB. The file is read again when it changes (checked at most
 * every 5 s).
 */
function fromFile(version: string): Set<string> | null {
  const now = Date.now()
  if (unloaded && now - fileCheckedAt < FILE_CHECK_MS) return unloaded
  fileCheckedAt = now
  try {
    const mtimeMs = statSync(unloadedFile()).mtimeMs
    if (unloaded && mtimeMs === fileMtimeMs) return unloaded
    const parsed = JSON.parse(readFileSync(unloadedFile(), 'utf8')) as { version?: string; keys?: string[] }
    if (comparableVersion(parsed.version) !== version || !Array.isArray(parsed.keys)) return null
    fileMtimeMs = mtimeMs
    rechecked.clear()
    unloaded = new Set(parsed.keys)
    return unloaded
  } catch {
    return null
  }
}

/** The apply layer, after each pass: computes the set from the scorecards, keeps it, and writes the file the server reads. */
export function refreshUnloadedEmployers(): number {
  unloaded = null
  injected = false
  const keys = computeUnloadedKeys()
  const versions = currentVersions()
  if (versions) {
    const file = unloadedFile()
    mkdirSync(path.dirname(file), { recursive: true })
    writeFileSync(`${file}.tmp`, JSON.stringify({ version: comparableVersion(versions.version), generatedAt: new Date().toISOString(), keys: [...keys] }))
    renameSync(`${file}.tmp`, file)
    fileMtimeMs = statSync(file).mtimeMs
    fileCheckedAt = Date.now()
  }
  return keys.size
}

/**
 * The keys of the employers left out: a stored scorecard on a pipeline version other than the current one (dev only), except the
 * employers that have a rubric grade (RubricGrades.ts, 2026-11-05: the version only said whose medals to trust).
 */
let derived: { base: ReadonlySet<string>; stamp: string; out: Set<string> } | null = null
export function unloadedEmployerKeys(): ReadonlySet<string> {
  const base = rawUnloadedEmployerKeys()
  if (base.size === 0) return base
  const graded = rubricGradeKeys()
  if (graded.keys.size === 0) return base
  if (derived && derived.base === base && derived.stamp === graded.stamp) return derived.out
  const out = new Set<string>()
  for (const key of base) if (!graded.keys.has(key)) out.add(key)
  derived = { base, stamp: graded.stamp, out }
  return out
}

function rawUnloadedEmployerKeys(): ReadonlySet<string> {
  if (isProduction()) return EMPTY
  if (injected && unloaded) return unloaded
  const versions = currentVersions()
  if (!versions) return EMPTY   // no export: the version-file check reports it, and nothing can be called out of date
  const filed = fromFile(comparableVersion(versions.version))
  if (filed) return filed
  if (unloaded) return unloaded
  return computeUnloadedKeys()
}

function computeUnloadedKeys(): Set<string> {
  const versions = currentVersions()
  if (!versions) return new Set()
  const current = comparableVersion(versions.version)
  let rows: Array<{ employer_key: string; saved_at_ms: number | null; stored: string | null }>
  let items: ReturnType<typeof appliedItemsByKey>
  try {
    const db = getCacheDb() as unknown as VersionsDb
    items = appliedItemsByKey(db)
    // (The version columns are added only by a connection that may write; the server's is read-only, so a database that has
    // none reads the derived version alone.)
    const hasStored = (db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>).some((c) => c.name === PIPELINE_COLUMN)
    rows = db.prepare(`SELECT employer_key, ${hasStored ? `CASE WHEN ${PIPELINE_COLUMN} IS NULL OR ${PIPELINE_COLUMN} = '' THEN json_extract(scorecard_json, '$.savedAtMs') END` : "json_extract(scorecard_json, '$.savedAtMs')"} AS saved_at_ms, ${hasStored ? PIPELINE_COLUMN : "''"} AS stored FROM scraped_employer_cache WHERE scorecard_json != ''`)
      .all() as Array<{ employer_key: string; saved_at_ms: number | null; stored: string | null }>
  } catch {
    return new Set()   // no scorecard column or table yet (a fresh database): nothing is scored, so nothing is out of date
  }
  const keys = new Set<string>()
  for (const row of rows) {
    // The census's/item's version for the answer; the stamped column when neither knows it.
    // The stamped column (the apply layer stamps it from that derivation) when there is one: reading it needs no scorecard JSON,
    // whose parse for every employer froze the server for 10-20 s at its first read (2026-11-03).
    const stored = comparableVersion(row.stored)
    const version = stored || answerPipelineVersion(row.employer_key, row.saved_at_ms, { items: items.get(row.employer_key) })
    // Out of date means a known version that is not the current one; an answer whose version nothing records is not called so.
    if (version && version !== current) keys.add(row.employer_key)
  }
  unloaded = keys
  return keys
}

/** When each left-out employer was last checked against the database again (ms). */
const rechecked = new Map<string, number>()
const RECHECK_MS = 30_000
let injected = false   // a test set the keys by hand: the database is not asked

/**
 * 2026-11-04: the apply layer re-scores employers while the server runs (the server only displays), so an employer in the
 * set may have been re-scored on the current pipeline since the layer last wrote the file. The full computation reads every
 * scorecard (50 s on a busy database), so only the layer does it; an employer that is asked about while in the
 * set is looked up again by its key (one row, at most every 30 s), and leaves the set once its stamped version is the
 * current one. The set only ever shrinks this way: the pipeline moves employers onto the current version, never off it.
 */
function recheck(set: Set<string>, employerKey: string): void {
  if (injected) return
  const now = Date.now()
  const last = rechecked.get(employerKey)
  if (last !== undefined && now - last < RECHECK_MS) return
  rechecked.set(employerKey, now)
  const versions = currentVersions()
  if (!versions) return
  try {
    const db = getCacheDb() as unknown as VersionsDb
    const row = db.prepare(`SELECT ${PIPELINE_COLUMN} AS stored FROM scraped_employer_cache WHERE employer_key = ? AND scorecard_json != ''`)
      .get(employerKey) as { stored?: string | null } | undefined
    if (row && comparableVersion(row.stored) === comparableVersion(versions.version)) {
      set.delete(employerKey)
      rechecked.delete(employerKey)
    }
  } catch {
    // The column is not there (a fresh database) or the read failed: the set stands.
  }
}

export function isUnloadedEmployer(employerKey: string): boolean {
  // 2026-11-05 (the owner): an employer with a rubric grade is loaded whatever pipeline version its summaries came from; the version
  // only said whose medals to trust, and the rubric grade replaced the medals (RubricGrades.ts).
  if (rubricGradeOf(employerKey)) return false
  const set = rawUnloadedEmployerKeys() as Set<string>
  if (set.size === 0 || !set.has(employerKey)) return false
  recheck(set, employerKey)
  return set.has(employerKey)
}

/** For tests: these keys (or null: compute again). */
export function setUnloadedEmployersForTesting(keys: Iterable<string> | null): void {
  unloaded = keys ? new Set(keys) : null
  injected = keys !== null
  rechecked.clear()
}
