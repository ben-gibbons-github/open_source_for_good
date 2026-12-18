/**
 * Which pipeline and which post-scoring weights every stored scorecard is on, and the dev server's refusal to run on a mix
 * (the owner, 2026-10-24: "If the server loads in dev mode with any employers from mismatched scoring versions / pipelines,
 * it throws an error and shuts down. I also want you to add another version tracking number: per employer post scoring
 * weights version ... Store that version in the server's database along with the pipeline version"; asked how to behave
 * while the alignment runs: "Strict now").
 *
 * Two columns beside scraped_employer_cache.scorecard_json (EmployerScorecardStore.ts):
 *   scorecard_pipeline_version  the pipeline version the employer's answer is ON (MAJOR.MINOR.PATCH[-pre]): for a hand answer
 *                               the version census's verdict for this stored answer (server/data/hand_answers.json
 *                               `versions`, HandAnswers.handAnswerVersion), else the version of the batch item that wrote it
 *                               (ai_batch_items.pipeline_version, its build metadata dropped)
 *   scorecard_weights_version   the weights version (python/pipeline_version.py WEIGHTS_VERSION, layer.json's
 *                               `weightsVersion`) that computed the stored scores
 * Saving a scorecard stamps both; at load the pipeline column is derived again for every scorecard (the census's verdict can
 * change without a save) and the re-score (SearchCompanyAiUnified.rescoreStoredScorecards) stamps the weights of every
 * scorecard whose scores it computes with the loaded weights, so a weights mismatch is left only where the stored scores
 * truly came from older weights.
 *
 * The current versions come from prompts/company_ai_v8/pipeline_version.json (`python3 python/pipeline_version.py export`).
 * In dev mode (NODE_ENV not production) the server checks every scorecard against them after loading (index.ts) and exits
 * non-zero on any mismatch; production never stops on this. No switch turns it off (the owner chose strict).
 */
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { loadScorecardConfig, scorecardConfigDir } from './CompanyScorecard.js'
import { handAnswerVersion } from './HandAnswers.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'
import { rubricGradeKeys } from './RubricGrades.js'
import { clearOverrideFailure, recordOverrideFailure, warnInsteadOfStopping } from './OverrideMode.js'

export interface CurrentVersions {
  /** python/pipeline_version.py VERSION. */
  version: string
  /** python/pipeline_version.py WEIGHTS_VERSION. */
  weightsVersion: string
}

export type VersionKind = 'pipeline' | 'weights'

interface Statement { all(...args: unknown[]): unknown[]; get(...args: unknown[]): unknown; run(...args: unknown[]): unknown }
/** The part of a node:sqlite DatabaseSync used here (a test passes its own in-memory one). */
export interface VersionsDb { prepare(sql: string): Statement; exec(sql: string): void }

const EXPORT_FILE = 'pipeline_version.json'
let current: CurrentVersions | null | undefined

/** The exported current versions (pipeline_version.json), or null when the file is missing or unreadable. */
export function currentVersions(): CurrentVersions | null {
  if (current !== undefined) return current
  try {
    const file = path.join(scorecardConfigDir(), EXPORT_FILE)
    const parsed = existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) as Partial<CurrentVersions> : null
    current = parsed && typeof parsed.version === 'string' && typeof parsed.weightsVersion === 'string'
      ? { version: parsed.version, weightsVersion: parsed.weightsVersion } : null
  } catch {
    current = null
  }
  return current
}

/** For tests: these versions in place of the file's (undefined: read the file again). */
export function setCurrentVersionsForTesting(versions: CurrentVersions | null | undefined): void {
  current = versions
}

/** A version as compared: MAJOR.MINOR.PATCH with any pre-release identifiers, without build metadata ('' when none). */
export function comparableVersion(version: unknown): string {
  return String(version ?? '').trim().split('+')[0]
}

/** The weights version of the layer that scores now (layer.json's `weightsVersion`, as loaded), '' without one. */
export function loadedWeightsVersion(): string {
  try {
    return String(loadScorecardConfig().layer?.weightsVersion ?? '')
  } catch {
    return ''
  }
}

// ── The pipeline version of a stored answer ─────────────────────────────────────────────────────────────────────────
/** An applied company-ai batch item: when it was applied, the version that wrote it, whether its apply failed. */
export interface AppliedItem { appliedAtMs: number; version: string; failed: boolean }

// The item that wrote a stored answer is applied just after the save (AiBatchResults marks it after its handler): within
// seconds (14,333 of 14,498 within 10 s, 2026-10-24). An item applied more than this after the save didn't write it.
const BOUND_MS = 10 * 60_000

function hasColumn(db: VersionsDb, table: string, column: string): boolean {
  try {
    return (db.prepare(`PRAGMA table_info(${table})`).all() as Array<{ name?: string }>).some((c) => c.name === column)
  } catch {
    return false
  }
}

/** Every key's applied company-ai items, oldest first (none without the batch tables or their version column). */
export function appliedItemsByKey(db: VersionsDb, key?: string): Map<string, AppliedItem[]> {
  const out = new Map<string, AppliedItem[]>()
  if (!hasColumn(db, 'ai_batch_items', 'pipeline_version')) return out
  const rows = db.prepare(`SELECT key, applied_at_ms, pipeline_version, apply_error FROM ai_batch_items
    WHERE task = 'company-ai' AND applied_at_ms > 0${key === undefined ? '' : ' AND key = ?'} ORDER BY applied_at_ms`)
    .all(...(key === undefined ? [] : [key])) as Array<{ key: string; applied_at_ms: number; pipeline_version: string | null; apply_error: string | null }>
  for (const row of rows) {
    const list = out.get(row.key) ?? []
    list.push({ appliedAtMs: Number(row.applied_at_ms), version: comparableVersion(row.pipeline_version), failed: Boolean(row.apply_error) })
    out.set(row.key, list)
  }
  return out
}

/** The version of the item that wrote the answer saved at `savedAtMs`: the first applied without error within BOUND_MS
 *  after it, else the last applied without error; '' when there is none (a live answer, or one older than the items). */
export function boundItemVersion(items: readonly AppliedItem[] | undefined, savedAtMs: number): string {
  const ok = (items ?? []).filter((item) => !item.failed)
  const bound = ok.find((item) => item.appliedAtMs >= savedAtMs && item.appliedAtMs - savedAtMs <= BOUND_MS)
  return (bound ?? ok[ok.length - 1])?.version ?? ''
}

/**
 * The pipeline version a stored answer is on: the census's for a hand answer it has read (bound to savedAtMs), else the
 * writing item's (`itemVersion` when the caller has it, as an answer being applied does; else the items' bound one).
 */
export function answerPipelineVersion(key: string, savedAtMs: unknown, options: { itemVersion?: string | null; items?: readonly AppliedItem[]; db?: VersionsDb } = {}): string {
  const hand = handAnswerVersion(key, savedAtMs)
  if (hand !== undefined) return comparableVersion(hand)
  if (options.itemVersion !== undefined && options.itemVersion !== null) return comparableVersion(options.itemVersion)
  const items = options.items ?? appliedItemsByKey(options.db ?? (getCacheDb() as unknown as VersionsDb), key).get(key)
  return boundItemVersion(items, Number(savedAtMs) || 0)
}

// ── The columns ─────────────────────────────────────────────────────────────────────────────────────────────────────
export const PIPELINE_COLUMN = 'scorecard_pipeline_version'
export const WEIGHTS_COLUMN = 'scorecard_weights_version'

/** Adds the two version columns to scraped_employer_cache when missing (EmployerScorecardStore's columns). */
export function ensureVersionColumns(db: VersionsDb): void {
  for (const column of [PIPELINE_COLUMN, WEIGHTS_COLUMN]) {
    if (!hasColumn(db, 'scraped_employer_cache', column)) db.exec(`ALTER TABLE scraped_employer_cache ADD COLUMN ${column} TEXT NOT NULL DEFAULT ''`)
  }
}

interface StoredRow { key: string; savedAtMs: number; pipeline: string; weights: string }

function storedRows(db: VersionsDb): StoredRow[] {
  const has = hasColumn(db, 'scraped_employer_cache', PIPELINE_COLUMN)
  const rows = db.prepare(`SELECT employer_key, json_extract(scorecard_json, '$.savedAtMs') AS saved_at_ms${has ? `, ${PIPELINE_COLUMN} AS pipeline, ${WEIGHTS_COLUMN} AS weights` : ''}
    FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ employer_key: string; saved_at_ms: number | null; pipeline?: string; weights?: string }>
  return rows.map((row) => ({ key: row.employer_key, savedAtMs: Number(row.saved_at_ms) || 0, pipeline: String(row.pipeline ?? ''), weights: String(row.weights ?? '') }))
}

/**
 * Derives every stored scorecard's pipeline version again and writes those that changed (the census's verdict on a hand
 * answer changes without a save; scorecards saved before 2026-10-24 have none). Returns how many it read and wrote.
 */
export function stampAnswerVersions(db: VersionsDb = getCacheDb() as unknown as VersionsDb): { checked: number; stamped: number } {
  ensureVersionColumns(db)
  const items = appliedItemsByKey(db)
  const update = db.prepare(`UPDATE scraped_employer_cache SET ${PIPELINE_COLUMN} = ? WHERE employer_key = ?`)
  let stamped = 0
  const rows = storedRows(db)
  for (const row of rows) {
    const version = answerPipelineVersion(row.key, row.savedAtMs, { items: items.get(row.key) })
    if (version === row.pipeline) continue
    update.run(version, row.key)
    stamped += 1
  }
  return { checked: rows.length, stamped }
}

// ── The check ───────────────────────────────────────────────────────────────────────────────────────────────────────
export interface VersionMismatch { key: string; kind: VersionKind; stored: string; current: string }

export interface VersionReport {
  /** Set when the check didn't run (the live site). */
  skipped?: 'production'
  current: CurrentVersions | null
  kinds: VersionKind[]
  /** Scorecards read. */
  checked: number
  /** What is wrong with the version files themselves (missing, not exported, weight files out of step). */
  problems: string[]
  mismatches: VersionMismatch[]
}

function repoPipelineVersions(): { version?: string; weightsVersion?: string } | null {
  // The repository's python/pipeline_version.py, three levels above prompts/company_ai_v8 (absent where only server/ is deployed).
  try {
    const file = path.resolve(scorecardConfigDir(), '../../../python/pipeline_version.py')
    if (!existsSync(file)) return null
    const text = readFileSync(file, 'utf8')
    return { version: /^VERSION = '([^']+)'/m.exec(text)?.[1], weightsVersion: /^WEIGHTS_VERSION = '([^']+)'/m.exec(text)?.[1] }
  } catch {
    return null
  }
}

function fileWeightsVersion(name: string): string | null {
  try {
    const file = path.join(scorecardConfigDir(), name)
    if (!existsSync(file)) return null
    return String((JSON.parse(readFileSync(file, 'utf8')) as { weightsVersion?: unknown }).weightsVersion ?? '')
  } catch {
    return ''
  }
}

/** What's wrong with the version files: no export, an export behind python/pipeline_version.py, weight files out of step. */
export function versionFileProblems(versions: CurrentVersions | null = currentVersions(), options: { repo?: { version?: string; weightsVersion?: string } | null; layerWeights?: string; files?: Record<string, string | null> } = {}): string[] {
  if (!versions) return [`prompts/company_ai_v8/${EXPORT_FILE} is missing or unreadable: run python3 python/pipeline_version.py export`]
  const problems: string[] = []
  const repo = options.repo !== undefined ? options.repo : repoPipelineVersions()
  if (repo?.version && repo.version !== versions.version) {
    problems.push(`${EXPORT_FILE} says pipeline ${versions.version}, python/pipeline_version.py says ${repo.version}: run python3 python/pipeline_version.py export`)
  }
  if (repo?.weightsVersion && repo.weightsVersion !== versions.weightsVersion) {
    problems.push(`${EXPORT_FILE} says weights ${versions.weightsVersion}, python/pipeline_version.py says ${repo.weightsVersion}: run python3 python/pipeline_version.py export`)
  }
  const files = options.files ?? {
    'layer.json': options.layerWeights ?? loadedWeightsVersion(),
    'category_balance.json': fileWeightsVersion('category_balance.json'),
    'display_layer.json': fileWeightsVersion('display_layer.json'),
  }
  for (const [name, version] of Object.entries(files)) {
    if (version !== null && version !== versions.weightsVersion) {
      problems.push(`${name} carries weights ${version || '(none)'}, the export ${versions.weightsVersion}: run python3 python/pipeline_version.py bump-weights --what "..." after editing a weight file`)
    }
  }
  return problems
}

/**
 * Every stored scorecard's versions against the current ones. `derive` reads the pipeline version as stampAnswerVersions
 * would write it, without writing (for a read-only database); otherwise the columns as stored.
 */
export function scoringVersionReport(options: { db?: VersionsDb; current?: CurrentVersions | null; kinds?: VersionKind[]; derive?: boolean; problems?: string[]; skipKeys?: ReadonlySet<string> } = {}): VersionReport {
  const db = options.db ?? (getCacheDb() as unknown as VersionsDb)
  const versions = options.current !== undefined ? options.current : currentVersions()
  const kinds = options.kinds ?? ['pipeline', 'weights']
  const problems = options.problems ?? versionFileProblems(versions)
  const rows = storedRows(db).filter((row) => !options.skipKeys?.has(row.key))
  const items = options.derive ? appliedItemsByKey(db) : null
  const mismatches: VersionMismatch[] = []
  if (versions) {
    for (const row of rows) {
      const pipeline = items ? answerPipelineVersion(row.key, row.savedAtMs, { items: items.get(row.key) }) : row.pipeline
      if (kinds.includes('pipeline') && pipeline !== comparableVersion(versions.version)) {
        mismatches.push({ key: row.key, kind: 'pipeline', stored: pipeline, current: versions.version })
      }
      if (kinds.includes('weights') && row.weights !== versions.weightsVersion) {
        mismatches.push({ key: row.key, kind: 'weights', stored: row.weights, current: versions.weightsVersion })
      }
    }
  }
  return { current: versions, kinds, checked: rows.length, problems, mismatches }
}

const EXAMPLES = 20

/** The report in words: counts by kind and by stored version, up to 20 example keys, and what to run. */
export function formatVersionReport(report: VersionReport): string {
  if (report.skipped) return `[ScoringVersions] Not checked (${report.skipped}).`
  const lines: string[] = []
  const now = report.current ? `pipeline ${report.current.version}, weights ${report.current.weightsVersion}` : 'no current versions'
  const pipeline = report.mismatches.filter((m) => m.kind === 'pipeline')
  const weights = report.mismatches.filter((m) => m.kind === 'weights')
  const employers = new Set(report.mismatches.map((m) => m.key)).size
  lines.push(`[ScoringVersions] ${report.checked} stored scorecards checked against ${now} (${report.kinds.join(' and ')}): `
    + `${employers} employers off it (${pipeline.length} on another pipeline version, ${weights.length} scored with other weights).`)
  for (const problem of report.problems) lines.push(`  version files: ${problem}`)
  for (const [kind, list] of [['pipeline', pipeline], ['weights', weights]] as const) {
    if (list.length === 0) continue
    const byVersion = new Map<string, number>()
    for (const m of list) byVersion.set(m.stored || '(none)', (byVersion.get(m.stored || '(none)') ?? 0) + 1)
    const top = [...byVersion.entries()].sort((a, b) => b[1] - a[1])
    lines.push(`  ${kind}: ${list.length} by stored version: ${top.slice(0, 12).map(([v, n]) => `${v} ${n}`).join(', ')}${top.length > 12 ? `, ... (${top.length} versions)` : ''}`)
  }
  const examples = report.mismatches.slice(0, EXAMPLES)
  if (examples.length > 0) {
    lines.push(`  examples (${examples.length} of ${report.mismatches.length}):`)
    for (const m of examples) lines.push(`    ${m.key}: ${m.kind} ${m.stored || '(none)'} (current ${m.current})`)
  }
  if (pipeline.length > 0) {
    lines.push('  To fix pipeline mismatches: bring every answer up to the current version (re-records via the score queue: '
      + 'python/experiments/version_align_2026_10_24/queue_rerecords.py; backfills), then refresh the hand answers\' versions '
      + '(python3 python/experiments/version_align_2026_10_24/census.py --stamp). While the dev server is down, '
      + '`npm run scoring-versions -- apply` (in server/) applies recorded answers.')
  }
  if (weights.length > 0) {
    lines.push('  To fix weights mismatches: re-score the stored answers with the current weights (the server re-scores them at '
      + 'start; those it skips: python3 python/ai_batch.py reapply --keys KEY,...).')
  }
  return lines.join('\n')
}

export class ScoringVersionError extends Error {
  constructor(public readonly report: VersionReport) {
    super(formatVersionReport(report))
    this.name = 'ScoringVersionError'
  }
}

const isProduction = () => process.env.NODE_ENV === 'production'

/**
 * The dev-mode check: throws a ScoringVersionError when a version file is wrong or any stored scorecard is off the current
 * versions; skipped on the live site (`production`, default NODE_ENV === 'production').
 */
export function checkScoringVersions(options: Parameters<typeof scoringVersionReport>[0] & { production?: boolean } = {}): VersionReport {
  const production = options.production ?? isProduction()
  if (production) return { skipped: 'production', current: null, kinds: options.kinds ?? ['pipeline', 'weights'], checked: 0, problems: [], mismatches: [] }
  const report = scoringVersionReport(options)
  if (report.problems.length > 0 || report.mismatches.length > 0) throw new ScoringVersionError(report)
  return report
}

/** index.ts: the check, and on a mismatch the report and exit 1 (dev mode only; the live site never stops on it). */
export function exitOnScoringVersionMismatch(stage: string, kinds: VersionKind[] = ['pipeline', 'weights']): void {
  if (isProduction()) return
  try {
    // Employers on another pipeline version are not loaded (UnloadedEmployers.ts), so they cannot stop the server: only the
    // scorecards that are loaded are checked, and the ones left out are counted.
    const left = unloadedEmployerKeys()
    // 2026-11-05 (the owner): an employer with a rubric grade is scored by the rubric, not by the medal pipeline, so the medal
    // pipeline's version does not apply to it (RubricGrades.ts).
    const graded = rubricGradeKeys().keys
    const report = checkScoringVersions({ kinds, skipKeys: graded.size === 0 ? left : new Set([...left, ...graded]) })
    clearOverrideFailure('ScoringVersions', stage)
    if (left.size > 0) console.warn(`[ScoringVersions] ${stage}: ${left.size} employers scored on a pipeline version other than ${report.current?.version} are NOT loaded (no scores or summaries, as if never scored) until they are re-scored.`)
    console.log(`[ScoringVersions] ${stage}: all ${report.checked} loaded scorecards on pipeline ${report.current?.version}`
      + `${kinds.includes('weights') ? `, weights ${report.current?.weightsVersion}` : ''}.`)
  } catch (error) {
    if (warnInsteadOfStopping()) {
      // a warning, not a stop (OverrideMode.ts, the owner 2026-11-03): the report is a warning and the banner's, and the server keeps running
      const lines = (error instanceof ScoringVersionError ? error.message : String(error)).split('\n')
      recordOverrideFailure({ source: 'ScoringVersions', stage, summary: lines[0].replace(/^\[ScoringVersions\]\s*/, ''), lines: lines.slice(1) })
      return
    }
    console.error(error instanceof ScoringVersionError ? error.message : error)
    console.error(`[ScoringVersions] ${stage}: the dev server stops (the owner, 2026-10-24: no dev server on a mix of scoring versions).`)
    process.exit(1)
  }
}
