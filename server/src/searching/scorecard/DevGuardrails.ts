/**
 * The owner's guardrails (2026-10-25: "add some guardrails to make sure everything is on the same page"), checked when the DEV
 * server starts, after the scoring-version check (index.ts), and printed by `npm run scoring-versions -- report` while it is
 * down. Any failure stops the dev server (exit 1) with counts, up to 20 examples and what to run; production never runs them.
 * The whole design, with how to fix each failure, is guardrails.md at the repository root.
 *
 *   1. reader grades      every employer with a stored scorecard has an averaged blind reader grade in the dev export
 *                         (cache/dev_reader_grades.json, written by a Claude session; DevReaderGrades.ts shows it on dev tiles),
 *                         unless the export lists it as deliberately excluded
 *   2. categories         every employer of an organisation type (its category) is scored on the same question set (the type's
 *                         questions in type_questions.json, those asked on a condition only when it holds) and with the current
 *                         weights version; reported category by category with each category's configuration fingerprint
 *   3. option sets        every stored answer holds only levels the live configuration offers (scorecard questions, the type,
 *                         the type questions' levels)
 *   4. one technique      every stored answer was written by the hand evidence pipeline (a Claude session or a scoring worker),
 *                         not a Gemini model answer or an answer of no known writer; counts by writer kind
 *   8. category chips    every evidence-scored employer (the hand pipeline's, as in 4) has at least 3 user-facing category chips
 *                         (impact.chips), each an employer impact category or 'none'; unscored employers are not checked
 *   5. sorted grades      the reader-grade export lists employers highest overall first
 *   6. scoring order      walking employers from the highest combined company vibe score (adjusted vibe rank + size bonus, the
 *                         rank export cache/dev_rank_order.json) down, the first floor(2n/3) positions (n = stored scorecards)
 *                         are all scored or settled (a name clash set aside, nothing to prepare, dropped, held for a reviewer): no gap
 *   9. dashboard current  scoringDashboard.html (repository root) has a stamp for the current pipeline and weights, generated within
 *                         dashboard_max_age_hours, covering the newest applied hand answer and the live scorecard count (ScoringDashboard.ts)
 *   7. formula lock       the rank export's combined scores are adjusted + sizeBonus(jobs) and its formula (version, sha256 of
 *                         the formula text) is the one this file carries (COMBINED_FORMULA_VERSION, combinedFormulaHash)
 *   sentinel              (2026-10-27) cache/sentinel.json (python/sentinel.py check): no critical alert, not stale while agents ran
                         (SentinelGuardrail.ts); before the checker holds
   11. checker holds     (2026-10-26) no employer has an open checker hold (CheckerHolds.ts): a checker places one with
 *                         python/checker_holds.py hold, and a reviewer clears it after a release
 *   10. evidence receipts (2026-10-26) every hand answer and release from evidence_receipts_cutover_ms has a verified receipt for each
 *                         item it cites (EvidenceReceipts.ts); earlier answers are counted as written before receipts
 *
 * The server reads only the two git-ignored exports under cache/, never the readers' or the ranks' own databases.
 */
import { createHash } from 'node:crypto'
import type { DatabaseSync } from 'node:sqlite'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../../database/connection.js'
import { EMPLOYER_RENAMES_FILE, employerNameKey, parseEmployerRenames } from '../../scraping/core/EmployerRenames.js'
import { categoryBalance } from './CategoryBalanceLayer.js'
import { loadScorecardConfig, SCORE_NAMES, type ScorecardConfig } from './CompanyScorecard.js'
import { withHandAnswers } from './HandAnswers.js'
import { getTypeQuestions, isWorkerBatchId, type AskedWhen, type LayerRow, type TypeQuestions } from './ScoreLayer.js'
import { CHIP_NONE, CHIPS_MIN, chipProblems } from '../EmployerImpactCategory.js'
import { currentVersions, type VersionsDb } from './ScoringVersions.js'
import { safetyChecks, setSafetyChecksForTesting } from './SafetyGuardrails.js'
import { accuracyChecks, setAccuracyChecksForTesting } from './AccuracyGuardrails.js'
import { batch3Checks, setBatch3ChecksForTesting, yellowFlagLog } from './ConfigGuardrails.js'
import { medalViewChecks } from './MedalViewGuardrails.js'
import { rebalanceChecks } from './RebalanceGuardrails.js'
import { openReceiptsDb, readGatewaySecret, receiptsCheck, receiptsDbFile } from './EvidenceReceipts.js'
import { checkerHoldsCheck } from './CheckerHolds.js'
import { sentinelCheck } from './SentinelGuardrail.js'
import { agreementCheck, readGradesExport, typeFromAnswers } from './AgreementGuardrail.js'
import { threshold } from './GuardrailThresholds.js'
import { dashboardGuardrailCheck } from './ScoringDashboard.js'
import { clearOverrideFailure, recordOverrideFailure, warnInsteadOfStopping } from './OverrideMode.js'
import { hidingCheck } from './HidingGuardrail.js'
import { unloadedEmployerKeys } from './UnloadedEmployers.js'

export interface GuardrailCheck {
  name: string
  ok: boolean
  /** One line: what was checked and the counts. */
  summary: string
  /** Detail lines (per category, by kind, examples). */
  lines: string[]
  /** What to run when it fails. */
  fix?: string
}

export interface GuardrailReport {
  skipped?: 'production'
  /** Stored scorecards read. */
  scorecards: number
  checks: GuardrailCheck[]
}

/** dashboard: the scoringDashboard.html file to check (undefined: the repository's; null: not checked, for tests). */
export interface GuardrailFiles { readerGrades: string; rankOrder: string; dashboard?: string | null; receipts?: string | null; sentinel?: string | null }

const DEFAULT_FILES = (): GuardrailFiles => ({
  readerGrades: path.resolve(process.cwd(), 'cache', 'dev_reader_grades.json'),
  rankOrder: path.resolve(process.cwd(), 'cache', 'dev_rank_order.json'),
  receipts: receiptsDbFile(),
  sentinel: path.resolve(process.cwd(), 'cache', 'sentinel.json'),
})
let files: GuardrailFiles = DEFAULT_FILES()

/** For tests: other export files (undefined: the cache/ ones again). */
export function setGuardrailFilesForTesting(given?: Partial<GuardrailFiles>): void {
  files = { ...DEFAULT_FILES(), ...(given === undefined ? {} : { dashboard: null, receipts: null, sentinel: null }), ...(given ?? {}) }
  // Tests that give their own exports check these checks only; batch 2's (SafetyGuardrails.test.ts) read the real renames and files.
  setSafetyChecksForTesting(given === undefined ? undefined : [])
  setAccuracyChecksForTesting(given === undefined ? undefined : [])   // batch 1 (AccuracyGuardrails.test.ts) has its own tests
  setBatch3ChecksForTesting(given === undefined ? undefined : [])   // batch 3 (ConfigGuardrails.test.ts, MedalPurityGuardrails.test.ts) has its own
}

const EXAMPLES = 20
const isProduction = () => process.env.NODE_ENV === 'production'

// ── The combined score's formula, locked (the owner, 2026-10-25) ────────────────────────────────────────────────────────
// The same text, constants and hash as the rank database's own module (which the server never reads: the export carries the
// version and hash it was written with, and this side rebuilds them). Golden cases: DevGuardrails.test.ts and the Python tests.
export const COMBINED_FORMULA_VERSION = '1.0.0'
/** [at least this many jobs, bonus], read top down; fewer than the last: SIZE_BONUS_FLOOR. */
export const SIZE_BONUS: ReadonlyArray<readonly [number, number]> = [[50, 7], [25, 3], [3, 0], [2, -3]]
export const SIZE_BONUS_FLOOR = -7
const CAUSES_FOR_GOOD = ['health_care', 'education', 'climate_environment', 'nonprofit_social', 'public_service', 'science_research', 'tech_for_good', 'arts_culture']
const ADJUSTED_METHOD = 'mid-rank percentile of the rank within its cause, read back on the pooled distribution of the causes for good ('
  + `${CAUSES_FOR_GOOD.join(', ')}); ordinary_business, staffing_agency and unclear keep the rank as given`

export function sizeBonus(jobs: number): number {
  for (const [atLeast, bonus] of SIZE_BONUS) if (jobs >= atLeast) return bonus
  return SIZE_BONUS_FLOOR
}

export function combinedScore(adjusted: number, jobs: number): number {
  return adjusted + sizeBonus(jobs)
}

export function combinedFormulaText(): string {
  const signed = (n: number) => (n >= 0 ? `+${n}` : `${n}`)
  const steps = `${SIZE_BONUS.map(([atLeast, bonus]) => `jobs>=${atLeast}:${signed(bonus)}`).join('; ')}; else:${signed(SIZE_BONUS_FLOOR)}`
  return `combined-score v${COMBINED_FORMULA_VERSION} | combined = adjusted + size_bonus(jobs) | adjusted = ${ADJUSTED_METHOD} | size_bonus = ${steps}`
}

export function combinedFormulaHash(): string {
  return createHash('sha256').update(combinedFormulaText()).digest('hex')
}

// ── The stored answers ─────────────────────────────────────────────────────────────────────────────────────────────────
type Answers = Record<string, any>

export interface StoredAnswer {
  key: string
  savedAtMs: number
  /** The stored answers with the employer's hand answers merged in, as the scorer reads them (HandAnswers.ts). */
  answers: Answers
  weights: string
  pipeline: string
}

function hasTable(db: VersionsDb, table: string): boolean {
  try {
    return Boolean(db.prepare('SELECT 1 FROM sqlite_master WHERE name = ?').get(table))
  } catch {
    return false
  }
}

function hasColumn(db: VersionsDb, table: string, column: string): boolean {
  try {
    return (db.prepare(`PRAGMA table_info(${table})`).all() as Array<{ name?: string }>).some((c) => c.name === column)
  } catch {
    return false
  }
}

/** Every stored scorecard's answers (hand answers merged in) and versions, from the answers' JSON alone. */
export function storedAnswers(db: VersionsDb, config: ScorecardConfig): StoredAnswer[] {
  const versions = hasColumn(db, 'scraped_employer_cache', 'scorecard_weights_version')
  const rows = db.prepare(`SELECT employer_key AS key, json_extract(scorecard_json, '$.answers') AS answers, json_extract(scorecard_json, '$.savedAtMs') AS saved
      ${versions ? ', scorecard_weights_version AS weights, scorecard_pipeline_version AS pipeline' : ''}
    FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ key: string; answers: string | null; saved: number | null; weights?: string; pipeline?: string }>
  const left = unloadedEmployerKeys()   // employers on another pipeline version are not loaded (UnloadedEmployers.ts)
  return rows.filter((row) => !left.has(row.key)).map((row) => {
    let answers: Answers = {}
    try {
      answers = (JSON.parse(String(row.answers ?? '{}')) as Answers | null) ?? {}
    } catch {
      answers = {}
    }
    const savedAtMs = Number(row.saved) || 0
    const merged = withHandAnswers(config, row.key, { answers, savedAtMs }).answers
    return { key: row.key, savedAtMs, answers: merged, weights: String(row.weights ?? ''), pipeline: String(row.pipeline ?? '') }
  })
}

const levelOf = (value: unknown): unknown => (value && typeof value === 'object' && !Array.isArray(value) ? (value as { level?: unknown }).level : value)
const typeOfAnswers = (answers: Answers): string => {
  const value = levelOf(answers?.impact?.organisation_type)
  return typeof value === 'string' ? value : String(value ?? '')
}
const given = (answers: Answers, part: string, field: string): unknown => {
  const holder = answers?.[part]
  return holder && typeof holder === 'object' && Object.prototype.hasOwnProperty.call(holder, field) ? holder[field] : undefined
}
const topExamples = (items: string[], n = EXAMPLES) => (items.length > n ? `${items.slice(0, n).join(', ')}, ... (${items.length})` : items.join(', '))

function readJson<T>(file: string): T | null {
  try {
    return existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as T) : null
  } catch {
    return null
  }
}

// ── 1 and 5: the reader grades ─────────────────────────────────────────────────────────────────────────────────────────
interface ReaderGradesExport {
  version?: number
  exportedAt?: string
  scoredAtExport?: number
  excluded?: Record<string, string>
  keys?: string[]
  grades?: Record<string, { overall?: number }>
}

const EXPORT_FIX = 'from a Claude session: status, cut a sheet, a fresh blind reader, add, then export-dev (howToVibeGrade.md 5 and 15); the dev server reads only the export'

export function readerGradesChecks(stored: readonly StoredAnswer[], file = files.readerGrades): GuardrailCheck[] {
  const data = readJson<ReaderGradesExport>(file)
  const name = 'reader grades'
  if (!data) {
    return [{ name, ok: false, summary: `${path.basename(file)} is missing or unreadable: no reader grade can be checked.`, lines: [], fix: EXPORT_FIX },
      { name: 'sorted grades', ok: false, summary: 'no export to check the order of.', lines: [], fix: EXPORT_FIX }]
  }
  const grades = data.grades ?? {}
  const excluded = data.excluded ?? {}
  const keys = data.keys ?? []
  const lines: string[] = []
  if (data.version !== 2 || keys.length === 0) {
    return [{ name, ok: false, summary: `${path.basename(file)} is the old format (no version 2 \`keys\` order): re-export it.`, lines: [], fix: EXPORT_FIX },
      { name: 'sorted grades', ok: false, summary: 'the old export states no order.', lines: [], fix: EXPORT_FIX }]
  }
  const missing = stored.filter((s) => !(s.key in grades) && !(s.key in excluded)).map((s) => s.key).sort()
  const exportedAt = Date.parse(String(data.exportedAt ?? ''))
  const newer = Number.isFinite(exportedAt) ? stored.filter((s) => s.savedAtMs > exportedAt).length : 0
  const storedKeys = new Set(stored.map((s) => s.key))
  const stale = Object.keys(grades).filter((k) => !storedKeys.has(k)).length
  lines.push(`export of ${data.exportedAt ?? '(no date)'}: ${Object.keys(grades).length} grades, ${Object.keys(excluded).length} excluded, `
    + `${data.scoredAtExport ?? '?'} scorecards at export, ${stored.length} now; ${newer} scorecards saved after the export; ${stale} grades of employers no longer scored`)
  if (Object.keys(excluded).length > 0) lines.push(`excluded (deliberately ungraded): ${Object.entries(excluded).map(([k, why]) => `${k} (${why.slice(0, 60)})`).join('; ')}`)
  if (missing.length > 0) lines.push(`examples: ${topExamples(missing)}`)
  const coverage: GuardrailCheck = {
    name,
    ok: missing.length === 0,
    summary: `${stored.length} stored scorecards ("every employer in the database" = every employer with a stored scorecard): ${missing.length} without a reader grade in the export.`,
    lines,
    ...(missing.length > 0 ? { fix: `read the ${missing.length} missing employers ${EXPORT_FIX}` } : {}),
  }
  // 5. Sorted, highest overall first, over the export's own order (`keys`; a JSON object's key order is not something to rely on).
  let broken: string | null = null
  for (let i = 1; i < keys.length && !broken; i += 1) {
    const [a, b] = [grades[keys[i - 1]]?.overall, grades[keys[i]]?.overall]
    if (typeof a !== 'number' || typeof b !== 'number' || a < b) broken = `${keys[i - 1]} (${a}) is listed above ${keys[i]} (${b})`
  }
  const covers = keys.length === Object.keys(grades).length && keys.every((k) => k in grades)
  const sorted: GuardrailCheck = {
    name: 'sorted grades',
    ok: !broken && covers,
    summary: broken ? `the export is not sorted highest overall first: ${broken}.`
      : !covers ? `the export's order lists ${keys.length} keys for ${Object.keys(grades).length} grades.`
        : `the export lists its ${keys.length} grades highest overall first.`,
    lines: [],
    ...(broken || !covers ? { fix: 'export-dev writes the grades in sorted order (ranked.tsv is the same view); re-run it' } : {}),
  }
  return [coverage, sorted]
}

// ── 2: one question set and one set of weights per category ────────────────────────────────────────────────────────────
function holds(answers: Answers, when: AskedWhen): boolean {
  const value = given(answers, when.part, when.field)
  const text = value === undefined || value === null ? when.missing ?? 'missing' : String(levelOf(value))
  return when.levels.includes(text)
}

/** The conditions under which a listed type question is asked: type_questions.json's askedWhen and the layer's `when` rows. */
export function conditionsByField(config: ScorecardConfig, typeQuestions: TypeQuestions | null): Map<string, AskedWhen[]> {
  const out = new Map<string, AskedWhen[]>()
  for (const [field, when] of Object.entries(typeQuestions?.askedWhen ?? {})) out.set(field, [when])
  const rows: LayerRow[] = SCORE_NAMES.flatMap((score) => config.layer?.scores[score]?.rows ?? [])
  for (const row of rows) {
    if (!row.field || !row.when) continue
    const list = out.get(row.field) ?? []
    const text = JSON.stringify(row.when)
    if (!list.some((w) => JSON.stringify(w) === text)) list.push({ part: row.when.part, field: row.when.field, levels: row.when.levels, missing: row.when.missing })
    out.set(row.field, list)
  }
  return out
}

/** The questions an employer of `type` with these answers is asked: the type's list, a conditional one only when a condition holds. */
export function askedQuestions(type: string, answers: Answers, typeQuestions: TypeQuestions | null, conditions: Map<string, AskedWhen[]>): string[] {
  const listed = typeQuestions?.types[type]?.questions ?? []
  return listed.filter((field) => {
    const when = conditions.get(field)
    return !when || when.some((w) => holds(answers, w))
  })
}

/** What a category is scored with, as one short hash: its question list, typed affine, its own layer rows, type and balance points. */
export function categoryFingerprint(type: string, config: ScorecardConfig, typeQuestions: TypeQuestions | null): string {
  const layer = config.layer
  const own = SCORE_NAMES.flatMap((score) => (layer?.scores[score]?.rows ?? []).filter((row) => row.onlyType === type)
    .map((row) => [score, row.question, row.levels, row.points]))
  const typed = Object.fromEntries(SCORE_NAMES.map((score) => [score, layer?.scores[score]?.typed?.[type] ?? null]))
  const balance = categoryBalance()?.types[type]?.points ?? null
  const text = JSON.stringify({ questions: typeQuestions?.types[type]?.questions ?? [], typed, own, typePoints: layer?.overall.typePoints[type] ?? 0, balance })
  return createHash('sha1').update(text).digest('hex').slice(0, 10)
}

export function categoryConsistencyCheck(stored: readonly StoredAnswer[], config: ScorecardConfig, typeQuestions: TypeQuestions | null, weightsVersion: string): GuardrailCheck {
  const conditions = conditionsByField(config, typeQuestions)
  const allTypeFields = new Set(Object.values(typeQuestions?.types ?? {}).flatMap((info) => info.questions))
  interface Cell { n: number; missing: string[]; weights: string[]; foreign: number }
  const byType = new Map<string, Cell>()
  const unknownType: string[] = []
  for (const s of stored) {
    const type = typeOfAnswers(s.answers)
    if (!typeQuestions?.types[type]) {
      unknownType.push(`${s.key} (type ${type || '(none)'})`)
      continue
    }
    const cell = byType.get(type) ?? { n: 0, missing: [], weights: [], foreign: 0 }
    cell.n += 1
    const asked = askedQuestions(type, s.answers, typeQuestions, conditions)
    const has = (field: string) => ['impact', 'audit', 'qualityOfLife'].some((part) => {
      const value = given(s.answers, part, field)
      return value !== undefined && value !== null
    })
    const missing = asked.filter((field) => !has(field))
    if (missing.length > 0) cell.missing.push(`${s.key} (${missing.join(', ')})`)
    if (weightsVersion && s.weights !== weightsVersion) cell.weights.push(`${s.key} (weights ${s.weights || '(none)'})`)
    const listed = new Set(typeQuestions.types[type].questions)
    if ([...allTypeFields].some((field) => !listed.has(field) && has(field))) cell.foreign += 1
    byType.set(type, cell)
  }
  const lines: string[] = []
  let failing = 0
  for (const [type, cell] of [...byType.entries()].sort((a, b) => b[1].n - a[1].n)) {
    const bad = cell.missing.length + cell.weights.length
    failing += bad
    lines.push(`${bad > 0 ? 'FAIL' : 'ok  '} ${type}: ${cell.n} employers, ${typeQuestions?.types[type]?.questions.length ?? 0} type questions, `
      + `config ${categoryFingerprint(type, config, typeQuestions)}, weights ${weightsVersion || '(none)'}; missing a question: ${cell.missing.length}, `
      + `other weights: ${cell.weights.length}, holding another type's fields (ignored by scoring): ${cell.foreign}`)
  }
  const examples = [...byType.values()].flatMap((cell) => [...cell.missing.map((m) => `missing ${m}`), ...cell.weights.map((w) => `weights ${w}`)])
  if (unknownType.length > 0) lines.push(`type not in the configuration (${unknownType.length}): ${topExamples(unknownType)}`)
  if (examples.length > 0) lines.push(`examples: ${topExamples(examples)}`)
  const total = failing + unknownType.length
  return {
    name: 'categories',
    ok: total === 0,
    summary: `${stored.length} scorecards in ${byType.size} categories: ${total} off their category's question set or weights `
      + `(${examples.filter((e) => e.startsWith('missing')).length} missing a type question it is asked, ${examples.filter((e) => e.startsWith('weights')).length} scored with other weights, ${unknownType.length} of a type the configuration lacks).`,
    lines,
    ...(total > 0 ? { fix: 'backfill or re-record the answers missing a question (python/experiments/version_align_2026_10_24: census.py --check, the score queue); '
      + 'the start re-score stamps the weights (those it skips: python3 python/ai_batch.py reapply --keys KEY,...); an employer of no listed type needs a type (never `other`)' } : {}),
  }
}

// ── 3: only the current option sets ────────────────────────────────────────────────────────────────────────────────────
export function optionSetsCheck(stored: readonly StoredAnswer[], config: ScorecardConfig, typeQuestions: TypeQuestions | null): GuardrailCheck {
  const allowed = new Map<string, Set<string>>()   // "part.field" -> levels
  for (const score of SCORE_NAMES) {
    for (const question of config.questions[score] ?? []) {
      const levels = new Set<string>(question.levels.map((level) => level.name))
      levels.add(config.unknown)
      if (question.fallback) levels.add(question.fallback)
      for (const old of Object.keys(config.levelRenames?.[question.key] ?? {})) levels.add(old)
      allowed.set(`${score}.${question.key}`, levels)
    }
  }
  // Type questions: the layer's labels (each level's name) and its rows' levels and defaults.
  const typeFields = new Set(Object.values(typeQuestions?.types ?? {}).flatMap((info) => info.questions))
  for (const field of typeFields) {
    const levels = new Set<string>(Object.keys(config.layer?.labels?.questions[field]?.names ?? {}))
    for (const score of SCORE_NAMES) {
      for (const row of config.layer?.scores[score]?.rows ?? []) {
        if (row.field !== field) continue
        for (const level of row.levels) levels.add(level)
        if (row.missing) levels.add(row.missing)
      }
    }
    levels.add(config.unknown)
    allowed.set(`impact.${field}`, levels)
  }
  const types = new Set(Object.keys(typeQuestions?.types ?? {}))
  const counts = new Map<string, { n: number; example: string }>()
  const bad = new Set<string>()
  for (const s of stored) {
    const type = typeOfAnswers(s.answers)
    if (!types.has(type)) {
      const k = `impact.organisation_type = ${type || '(none)'}`
      counts.set(k, { n: (counts.get(k)?.n ?? 0) + 1, example: counts.get(k)?.example ?? s.key })
      bad.add(s.key)
    }
    for (const [name, levels] of allowed) {
      const [part, field] = name.split('.')
      const raw = given(s.answers, part, field)
      const value = levelOf(raw)
      if (typeof value !== 'string' || value === '') continue
      if (levels.has(value)) continue
      const k = `${name} = ${value}`
      counts.set(k, { n: (counts.get(k)?.n ?? 0) + 1, example: counts.get(k)?.example ?? s.key })
      bad.add(s.key)
    }
  }
  const lines = [...counts.entries()].sort((a, b) => b[1].n - a[1].n).slice(0, EXAMPLES)
    .map(([k, { n, example }]) => `${k}: ${n} (e.g. ${example})`)
  if (counts.size > EXAMPLES) lines.push(`... ${counts.size} distinct off-option values`)
  return {
    name: 'option sets',
    ok: bad.size === 0,
    summary: `${stored.length} scorecards against ${allowed.size} questions' current levels and ${types.size} types: ${bad.size} employers hold a level or type the configuration no longer offers.`,
    lines,
    ...(bad.size > 0 ? { fix: 'a level the configuration no longer offers: add it to levelRenames (scorecard.json) when it was renamed, else re-answer the question (hand_score.py update KEY); a type outside type_questions.json: re-type the answer' } : {}),
  }
}

// ── 4: one writing technique ───────────────────────────────────────────────────────────────────────────────────────────
interface LatestItem { localId: string; model: string }

function latestItems(db: VersionsDb): Map<string, LatestItem> {
  const out = new Map<string, LatestItem>()
  if (!hasTable(db, 'ai_batch_items')) return out
  const jobs = hasTable(db, 'ai_batch_jobs')
  const rows = db.prepare(`SELECT i.key, i.local_id${jobs ? ', j.model' : ', NULL AS model'} FROM ai_batch_items i
      ${jobs ? 'LEFT JOIN ai_batch_jobs j ON j.local_id = i.local_id' : ''}
    WHERE i.task = 'company-ai' AND i.applied_at_ms > 0 ORDER BY i.applied_at_ms`).all() as Array<{ key: string; local_id: string; model: string | null }>
  for (const row of rows) {
    const model = String(row.model ?? '')
    // A re-apply or re-check item re-saves an answer another item wrote: not a writer.
    if (model === 'reapply' || model === 'recheck') continue
    out.set(row.key, { localId: String(row.local_id ?? ''), model })
  }
  return out
}

/** The kind of writer behind a stored answer: 'hand (scoring worker)', 'hand (Claude session)', 'hand (item only, answer unmarked)', 'model: <name>' or 'unknown (...)'. */
export function writerKind(answers: Answers, item: LatestItem | undefined): string {
  const audit = answers?.audit ?? {}
  const handItem = item?.model.startsWith('claude-hand') || /^hand-/.test(item?.localId ?? '')
  if (audit.answered_by === 'hand') {
    return audit.scored_by === 'worker' || isWorkerBatchId(item?.localId) ? 'hand (scoring worker)' : 'hand (Claude session)'
  }
  if (handItem) return 'hand (item only, answer unmarked)'
  if (item?.model) return `model: ${item.model}`
  return item ? 'unknown (item of no model, answer not marked hand)' : 'unknown (no batch item, answer not marked hand)'
}

export function writerKindsCheck(stored: readonly StoredAnswer[], db: VersionsDb): GuardrailCheck {
  const items = latestItems(db)
  const counts = new Map<string, number>()
  const failing: string[] = []
  for (const s of stored) {
    const kind = writerKind(s.answers, items.get(s.key))
    counts.set(kind, (counts.get(kind) ?? 0) + 1)
    if (!kind.startsWith('hand')) failing.push(`${s.key} (${kind})`)
  }
  const lines = [...counts.entries()].sort((a, b) => b[1] - a[1]).map(([kind, n]) => `${kind.startsWith('hand') ? 'ok  ' : 'FAIL'} ${kind}: ${n}`)
  if (failing.length > 0) lines.push(`examples: ${topExamples(failing)}`)
  return {
    name: 'one technique',
    ok: failing.length === 0,
    summary: `${stored.length} scorecards by writer kind: ${failing.length} not written by the hand evidence pipeline (a Claude session or a scoring worker on python/hand_score.py).`,
    lines,
    ...(failing.length > 0 ? { fix: 're-record them with the hand pipeline (python/experiments/tools/score_queue.py add KEY ..., then the scoring workers; `scoring-versions apply` lands the answers while the dev server is down)' } : {}),
  }
}

// ── 8: user-facing category chips ──────────────────────────────────────────────────────────────────────────────────────
const CHIPS_FIX = 'a legal chips list is a `chips:` line of at least 3 values (python/chips.py LEGAL); backfill by code: python3 python/experiments/version_align_2026_10_24/chips_backfill.py, then python3 python/experiments/tools/vibe_server.py backfill; a new answer: `chips:` in the hand_score.py add file (an update task takes python/chips.py derive)'

/**
 * 8 (the owner, 2026-10-25): every EVIDENCE-SCORED employer (a stored scorecard the hand evidence pipeline wrote: writerKind
 * 'hand ...', the same definition as guardrail 4) carries at least 3 user-facing category chips (impact.chips, hand answers'
 * overlay merged in), each a legal value: an employer impact category or 'none'. Employers not scored by that system are not checked.
 */
export function chipsCheck(stored: readonly StoredAnswer[], db: VersionsDb): GuardrailCheck {
  const items = latestItems(db)
  const bad: string[] = []
  const reasons = new Map<string, number>()
  let scored = 0
  let real = 0
  for (const s of stored) {
    if (!writerKind(s.answers, items.get(s.key)).startsWith('hand')) continue
    scored++
    const chips = s.answers?.impact?.chips
    const problems = chipProblems(chips)
    if (problems.length === 0) {
      if ((chips as string[]).some((c) => c !== CHIP_NONE)) real++
      continue
    }
    bad.push(`${s.key} (${problems.join('; ')})`)
    const why = Array.isArray(chips) ? (chips.length < CHIPS_MIN ? `fewer than ${CHIPS_MIN}` : 'illegal value or repeat') : 'none stored'
    reasons.set(why, (reasons.get(why) ?? 0) + 1)
  }
  const lines = [...reasons.entries()].sort((a, b) => b[1] - a[1]).map(([why, n]) => `FAIL ${why}: ${n}`)
  lines.push(`${scored - bad.length} of ${scored} evidence-scored employers hold a legal list; ${real} with at least one real category (the rest are all 'none')`)
  if (bad.length > 0) lines.push(`examples: ${topExamples(bad)}`)
  return {
    name: 'category chips',
    ok: bad.length === 0,
    summary: `${scored} evidence-scored employers (of ${stored.length} stored scorecards): ${bad.length} without at least ${CHIPS_MIN} legal chips.`,
    lines,
    ...(bad.length > 0 ? { fix: CHIPS_FIX } : {}),
  }
}

// ── 6 and 7: the scoring order and its formula ─────────────────────────────────────────────────────────────────────────
interface RankExport {
  version?: number
  exportedAt?: string
  total?: number
  window?: number
  formula?: { version?: string; hash?: string; text?: string; sizeBonus?: number[][]; floor?: number }
  /** [key, combined, adjusted, jobs] from the top, highest combined score first. */
  prefix?: Array<[string, number, number, number]>
  /** Scored employers ranked below the window: key -> [position, combined, adjusted, jobs]. */
  beyond?: Record<string, [number, number, number, number]>
  /** The queue's status of every unscored employer in the window ('settled: ...' is never a gap). */
  queueStatus?: Record<string, string>
}

/** {old employer key -> new employer key} over every source of the renames file: a ranked key the server renamed counts as scored when its new key is. */
export function renamedKeys(file = EMPLOYER_RENAMES_FILE): Map<string, string> {
  const out = new Map<string, string>()
  let text = ''
  try {
    text = existsSync(file) ? readFileSync(file, 'utf8') : ''
  } catch {
    return out
  }
  for (const names of parseEmployerRenames(text).values()) {
    for (const [oldKey, rules] of names) {
      const rule = rules.find((r) => !r.prefix) ?? rules[0]
      if (rule) out.set(oldKey, employerNameKey(rule.newName))
    }
  }
  return out
}

/** The no-gaps window (the owner, 2026-10-25: "no gaps in n * 2 /3 where n is the number of evidence scored employers"): floor(2n/3) positions. */
export function scoringWindow(n: number): number {
  return Math.floor((threshold('scoring_window_numerator') * n) / threshold('scoring_window_denominator'))
}

const RANK_FIX = 'score the gap employers in the order (python/experiments/tools/score_queue.py, the scoring workers) or settle them (same-name, dropped, not-preparable), then re-run export-dev'

export function rankOrderChecks(stored: readonly StoredAnswer[], file = files.rankOrder, renames: Map<string, string> = renamedKeys()): GuardrailCheck[] {
  const data = readJson<RankExport>(file)
  if (!data) {
    return [{ name: 'scoring order', ok: false, summary: `${path.basename(file)} is missing or unreadable: the scoring order cannot be checked.`, lines: [], fix: 'from a Claude session: export-dev (it writes the rank export too)' },
      { name: 'formula lock', ok: false, summary: 'no rank export carries the formula.', lines: [], fix: 'from a Claude session: export-dev' }]
  }
  const scored = new Set(stored.map((s) => s.key))
  const isScored = (key: string) => scored.has(key) || scored.has(renames.get(key) ?? '')
  const prefix = data.prefix ?? []
  const beyond = data.beyond ?? {}
  const status = data.queueStatus ?? {}
  // 7. The formula.
  const formulaLines: string[] = []
  const formula = data.formula ?? {}
  const problems: string[] = []
  if (formula.version !== COMBINED_FORMULA_VERSION || formula.hash !== combinedFormulaHash()) {
    problems.push(`the export was written with formula ${formula.version ?? '?'} ${String(formula.hash ?? '').slice(0, 12)}, this server locks ${COMBINED_FORMULA_VERSION} ${combinedFormulaHash().slice(0, 12)}`)
  }
  let offFormula = 0
  const offExamples: string[] = []
  const check = (key: string, combined: number, adjusted: number, jobs: number) => {
    if (Math.abs(combined - combinedScore(adjusted, jobs)) > 1e-6) {
      offFormula += 1
      if (offExamples.length < EXAMPLES) offExamples.push(`${key}: combined ${combined}, adjusted ${adjusted} + bonus(${jobs} jobs) ${sizeBonus(jobs)}`)
    }
  }
  for (const [key, combined, adjusted, jobs] of prefix) check(key, combined, adjusted, jobs)
  for (const [key, [, combined, adjusted, jobs]] of Object.entries(beyond)) check(key, combined, adjusted, jobs)
  if (offFormula > 0) problems.push(`${offFormula} exported rows are not adjusted + sizeBonus(jobs)`)
  formulaLines.push(`formula ${COMBINED_FORMULA_VERSION} sha256 ${combinedFormulaHash().slice(0, 16)}: ${combinedFormulaText()}`)
  if (offExamples.length > 0) formulaLines.push(`examples: ${offExamples.join('; ')}`)
  const formulaCheck: GuardrailCheck = {
    name: 'formula lock',
    ok: problems.length === 0,
    summary: problems.length === 0 ? `${prefix.length + Object.keys(beyond).length} exported combined scores are adjusted + sizeBonus(jobs) under formula ${COMBINED_FORMULA_VERSION}.`
      : `${problems.join('; ')}.`,
    lines: formulaLines,
    ...(problems.length > 0 ? { fix: 'the formula lives in one place on each side (rank_db.py COMBINED_*; this file); a changed formula is a new version on both, then build-queue and export-dev' } : {}),
  }
  // 6. No gap in the first floor(2n/3) positions (the owner, 2026-10-25), n = stored scorecards (the same rows rank_db.py counts).
  const n = stored.length
  const window = scoringWindow(n)
  const windowFits = window <= prefix.length
  const above = new Map<string, number>()
  const examples: string[] = []
  let firstGap: string | null = null
  let gapFreePrefix = prefix.length
  let gaps = 0
  let scoredInWindow = 0
  for (let pos = 0; pos < Math.min(prefix.length, window); pos += 1) {
    const [key, combined, , jobs] = prefix[pos]
    if (isScored(key)) {
      scoredInWindow += 1
      continue
    }
    const state = status[key] ?? 'never claimed'
    above.set(state, (above.get(state) ?? 0) + 1)
    if (state.startsWith('settled')) continue
    gaps += 1
    if (!firstGap) firstGap = `position ${pos} ${key} (combined ${combined}, ${jobs} jobs, ${state})`
    if (examples.length < EXAMPLES) examples.push(`${pos} ${key} (${combined}, ${state})`)
  }
  for (let pos = 0; pos < prefix.length; pos += 1) {
    if (!isScored(prefix[pos][0]) && !(status[prefix[pos][0]] ?? 'never claimed').startsWith('settled')) {
      gapFreePrefix = pos
      break
    }
  }
  const scoredBeyond = Object.entries(beyond).filter(([key]) => isScored(key))
  // A scored employer is in the ranks under its own key or under a key the renames file moved to it (window or beyond).
  const ranked = new Set<string>()
  for (const key of [...prefix.map(([k]) => k), ...Object.keys(beyond)]) {
    ranked.add(key)
    const renamed = renames.get(key)
    if (renamed) ranked.add(renamed)
  }
  const unranked = stored.filter((s) => !ranked.has(s.key)).length
  const lines = [`the export of ${data.exportedAt ?? '(no date)'}: ${data.total ?? '?'} ranked employers (the set: every employer with jobs in the search index when ranked), the top ${prefix.length} exported; `
    + `n = ${n} evidence-scored employers (stored scorecards), so the window is the first floor(2n/3) = ${window} positions; ${scoredInWindow} scored in it, ${scoredBeyond.length} scored below the exported top; `
    + `${unranked} scored employers are not in the ranks; ${gaps} gaps in the window; gap-free prefix ${gapFreePrefix}`]
  if (above.size > 0) lines.push(`unscored in the window, by status: ${[...above.entries()].sort((a, b) => b[1] - a[1]).map(([s, c]) => `${s} ${c}`).join(', ')}`)
  if (firstGap) lines.push(`first gap: ${firstGap}`)
  if (examples.length > 1) lines.push(`examples: ${examples.slice(1).join('; ')}`)
  const ok = gaps === 0 && windowFits
  const orderCheck: GuardrailCheck = {
    name: 'scoring order',
    ok,
    summary: !windowFits ? `the window (${window} positions, n = ${n}) is longer than the exported top ${prefix.length}: the order cannot be checked.`
      : gaps === 0 ? `no gap: the first ${window} ranked positions (floor(2n/3), n = ${n}) are all scored or settled.`
      : `${gaps} gaps in the first ${window} ranked positions (floor(2n/3), n = ${n}): unscored, unsettled employers (first: ${firstGap}).`,
    lines,
    ...(!ok ? { fix: windowFits ? RANK_FIX : 'from a Claude session: export-dev (it exports at least the whole window)' } : {}),
  }
  return [orderCheck, formulaCheck]
}

// ── The report ─────────────────────────────────────────────────────────────────────────────────────────────────────────
export function guardrailReport(options: { db?: VersionsDb; config?: ScorecardConfig; production?: boolean } = {}): GuardrailReport {
  if (options.production ?? isProduction()) return { skipped: 'production', scorecards: 0, checks: [] }
  const db = options.db ?? (getCacheDb() as unknown as VersionsDb)
  const config = options.config ?? loadScorecardConfig()
  const typeQuestions = getTypeQuestions()
  const stored = storedAnswers(db, config)
  const weights = currentVersions()?.weightsVersion ?? ''
  const checks: GuardrailCheck[] = [
    ...readerGradesChecks(stored),
    categoryConsistencyCheck(stored, config, typeQuestions, weights),
    optionSetsCheck(stored, config, typeQuestions),
    writerKindsCheck(stored, db),
    chipsCheck(stored, db),
    ...rankOrderChecks(stored),
    // Batch 2, data safety and process (SafetyGuardrails.ts): renames, hide rules, clean image, and the Python checks' result file.
    ...safetyChecks(stored),
    // 2026-10-29 (the owner): every employer the hide rules hide is hidden by the live site's own code, under every name it is reached
    // by, and none is hidden without a rule (HidingGuardrail.ts)
    hidingCheck(stored.map((s) => s.key)),
    // Batch 1, answer accuracy (AccuracyGuardrails.ts): citations, figures, people helped, grave consistency, clean summaries, the ledger export.
    ...accuracyChecks(db, config),
    // Batch 3, medal purity and live-config integrity (MedalPurityGuardrails.ts, ConfigGuardrails.ts), and its Python result file.
    ...batch3Checks(db, config),
    // Batch 4, the medal view (MedalViewGuardrails.ts, 2026-10-25): the trays' order, every medal shown in the tray and to the agents.
    ...medalViewChecks(stored, config),
    // Batch 5, the re-balance asserts (RebalanceGuardrails.ts, 2026-10-26): a medal re-balance on record, the user-facing one after and
    // against it, one user-facing score on every output path, and (R4, 2026-10-26) one curve for every employer, whatever its type.
    ...rebalanceChecks(stored, config),
  ]
  // 2026-10-26 (the owner: "an assert on dev server load if the progress on scoring isn't updated on scoringDashboard.html"): the
  // page's stamp is current (ScoringDashboard.ts). Just before the agreement check, which stays last.
  // 2026-10-26 (the owner: "the double checking agents should be able to put a hold"): checker holds (CheckerHolds.ts, guardrail 11): no
  // hold placed by a checker is open. Before the evidence receipts, the dashboard and the agreement, which stay last.
  // 2026-10-27 (the owner's safeguards): the sentinel (SentinelGuardrail.ts, guardrail "sentinel"): its last run (cache/sentinel.json)
  // has no critical alert and is not stale while agents run. Before the checker holds, which stay before the receipts.
  if (files.sentinel !== null) {
    checks.push(sentinelCheck(files.sentinel ?? DEFAULT_FILES().sentinel!, Date.now(), threshold('sentinel_max_age_hours') * 3600 * 1000))
  }
  checks.push(checkerHoldsCheck(db))
  // 2026-10-26 (the owner): evidence receipts (EvidenceReceipts.ts, guardrail 10): every hand answer from the cutover proves the items it
  // cites were opened whole. Before the dashboard and the agreement, which stay last.
  if (files.receipts !== null) {
    checks.push(receiptsCheck({ db: db as unknown as { prepare(sql: string): { all(...args: unknown[]): unknown[] } },
      receipts: openReceiptsDb(files.receipts ?? receiptsDbFile()), secret: readGatewaySecret(), cutoffMs: threshold('evidence_receipts_cutover_ms') }))
  }
  if (files.dashboard !== null) checks.push(dashboardGuardrailCheck(db, stored.length, files.dashboard))
  // Last (the owner, 2026-10-26: "put this new assert last"): the agreement between evidence scores and vibe grades, measured only
  // once every check above passes (AgreementGuardrail.ts); until then it reports WAITING and still blocks the start.
  const typeByKey = new Map(stored.map((s) => [s.key, typeFromAnswers(s.answers)]))
  checks.push(agreementCheck(db as unknown as DatabaseSync, checks, readGradesExport(files.readerGrades), (key) => typeByKey.get(key)))
  return { scorecards: stored.length, checks }
}

export function formatGuardrailReport(report: GuardrailReport): string {
  if (report.skipped) return `[Guardrails] Not checked (${report.skipped}).`
  const failed = report.checks.filter((c) => !c.ok)
  const lines = [`[Guardrails] ${report.checks.length} checks on ${report.scorecards} stored scorecards: ${failed.length === 0 ? 'all pass' : `${failed.length} failed (${failed.map((c) => c.name).join(', ')})`}.`]
  for (const check of report.checks) {
    lines.push(`  ${check.ok ? 'ok  ' : 'FAIL'} ${check.name}: ${check.summary}`)
    for (const line of check.lines) lines.push(`         ${line}`)
    if (!check.ok && check.fix) lines.push(`         to fix: ${check.fix}`)
  }
  if (failed.length > 0) lines.push('  The whole design and every fix: guardrails.md (repository root).')
  return lines.join('\n')
}

export class GuardrailError extends Error {
  constructor(public readonly report: GuardrailReport) {
    super(formatGuardrailReport(report))
    this.name = 'GuardrailError'
  }
}

/** The dev-mode check: throws a GuardrailError when any guardrail fails; skipped on the live site. */
export function checkGuardrails(options: Parameters<typeof guardrailReport>[0] = {}): GuardrailReport {
  const report = guardrailReport(options)
  if (report.checks.some((check) => !check.ok)) throw new GuardrailError(report)
  return report
}

/** index.ts: the checks, and on a failure the report and exit 1 (dev mode only; the live site never stops on them). */
export function exitOnGuardrailFailure(stage: string): void {
  if (isProduction()) return
  try {
    const report = checkGuardrails()
    clearOverrideFailure('Guardrails', stage)
    console.log(`[Guardrails] ${stage}: all ${report.checks.length} guardrails hold on ${report.scorecards} stored scorecards.`)
    console.log(`[Guardrails] ${yellowFlagLog()}`)   // batch 3's warnings (N1, N3): never stop the server
  } catch (error) {
    if (warnInsteadOfStopping() && error instanceof GuardrailError) {
      // npm run override (OverrideMode.ts): each failing guardrail is a warning and a banner line; the server keeps running
      const failed = error.report.checks.filter((check) => !check.ok)
      recordOverrideFailure({
        source: 'Guardrails', stage,
        summary: `${failed.length} of ${error.report.checks.length} guardrails fail on ${error.report.scorecards} stored scorecards: `
          + failed.map((check) => check.name).join(', '),
        lines: failed.flatMap((check) => [`  ${check.name}: ${check.summary}`, ...check.lines.slice(0, 5).map((line) => `    ${line}`),
          ...(check.fix ? [`    to fix: ${check.fix}`] : [])]),
      })
      return
    }
    console.error(error instanceof GuardrailError ? error.message : error)
    console.error(`[Guardrails] ${stage}: the dev server stops (the owner, 2026-10-25: guardrails so that everything is on the same page).`)
    process.exit(1)
  }
}
