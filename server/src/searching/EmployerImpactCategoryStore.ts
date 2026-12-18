import { mkdirSync, readFileSync, renameSync, statSync, writeFileSync } from 'node:fs'
import path from 'node:path'
import { getCacheDb } from '../database/connection.js'
import { employerImpactCategoryFromLabel, isEmployerImpactCategory, type EmployerImpactCategory } from './EmployerImpactCategory.js'
import { handAnswers } from './scorecard/HandAnswers.js'
import { loadScorecardConfig } from './scorecard/CompanyScorecard.js'
import { balanceFor, purposeRows } from './scorecard/CategoryBalanceLayer.js'
import { userFacingScoresOf, type UserFacingScores } from './SearchCompanyAiUnified.js'
import { listEmployerScorecardKeys, scorecardGeneration } from './scorecard/EmployerScorecardStore.js'
import { rubricGradeKeys, rubricGradeOf, rubricGradesActive } from './scorecard/RubricGrades.js'

const CACHE_TTL_MS = 5 * 60_000

let cachedMap: Map<string, EmployerImpactCategory[]> = new Map()
let cachedAt = 0
let cachedGeneration = -1

// The two reads below as small indexes (2026-10-17, the server optimizer): each rebuild read every scorecard's JSON (~700 MB,
// most of it cited sources) and scanned all ~279,000 employer rows: 2.5 s with the file cached, 10-24 s without, on the
// event loop of whichever search came after the 5 minutes (or 30 s after a scorecard was saved). The type index holds the
// four fields as SQLite's json_extract gives them, kept up to date by SQLite on every scorecard write, so the query reads
// the same values without opening a row; the classification index holds the rows the classification query keeps. Built
// once (one pass over those rows, the first time only); the queries and their answers are unchanged.
let readIndexesReady = false

function ensureReadIndexes(): void {
  if (readIndexesReady) return
  readIndexesReady = true
  try {
    listEmployerScorecardKeys()   // its columns exist
    const db = getCacheDb()
    db.exec(`CREATE INDEX IF NOT EXISTS scraped_employer_cache_scorecard_type ON scraped_employer_cache (employer_key,
      json_extract(scorecard_json, '$.answers.impact.organisation_type'), json_extract(scorecard_json, '$.scores.audit'),
      json_extract(scorecard_json, '$.scores.impact'), json_extract(scorecard_json, '$.scores.qualityOfLife')) WHERE scorecard_json != ''`)
    db.exec("CREATE INDEX IF NOT EXISTS scraped_employer_cache_classified ON scraped_employer_cache (employer_key, classification_json) WHERE TRIM(classification_json) != ''")
  } catch (error) {
    // Without them the queries read the table as before.
    console.warn('[EmployerImpactCategoryStore] Indexes for the category reads failed:', error)
  }
}

function normalizeEmployerKey(value: unknown): string {
  return String(value ?? '').trim().toLowerCase()
}

function parseClassificationCategories(classificationJson: string): EmployerImpactCategory[] {
  try {
    const parsed = JSON.parse(classificationJson) as Record<string, unknown>
    const rawValues = [parsed.primary_category, parsed.secondary_category, parsed.tertiary_category]
    const categories: EmployerImpactCategory[] = []
    for (const raw of rawValues) {
      const category = employerImpactCategoryFromLabel(raw)
      if (category && !categories.includes(category)) {
        categories.push(category)
      }
    }
    return categories
  } catch {
    return []
  }
}

function loadEmployerImpactCategoryMap(): Map<string, EmployerImpactCategory[]> {
  try {
    const db = getCacheDb()
    const rows = db.prepare(
      "SELECT employer_key, classification_json FROM scraped_employer_cache WHERE TRIM(classification_json) != ''",
    ).all() as Array<{ employer_key?: string; classification_json?: string }>

    const map = new Map<string, EmployerImpactCategory[]>()
    for (const row of rows) {
      const key = normalizeEmployerKey(row.employer_key)
      if (!key) {
        continue
      }
      const categories = parseClassificationCategories(String(row.classification_json ?? ''))
      if (categories.length > 0) {
        map.set(key, categories)
      }
    }
    return map
  } catch {
    return new Map()
  }
}

/**
 * 9.14.0 (the owner, 2026-10-09: "combine that with the main call so there's no second pass & every employer gets
 * categorized"): an employer's categories come from its scorecard's organisation type, which the main call answers with
 * the item it rests on (scorecard.json typeCategories), for an employer that clears the impact badge's bar as the separate
 * pass required (EmployerBadgeEligibility.ts); one whose answers predate the question keeps what that pass stored.
 */
function loadTypeCategoryMap(): Map<string, EmployerImpactCategory[]> {
  const map = new Map<string, EmployerImpactCategory[]>()
  try {
    const byType = loadScorecardConfig().typeCategories ?? {}
    // Only the four fields read here, by SQLite (2026-10-17: parsing every scorecard in full took ~11 s).
    listEmployerScorecardKeys()   // its columns and index exist
    const rows = getCacheDb().prepare(`SELECT employer_key AS key,
        json_extract(scorecard_json, '$.answers.impact.organisation_type') AS type,
        json_extract(scorecard_json, '$.scores.audit') AS audit, json_extract(scorecard_json, '$.scores.impact') AS impact,
        json_extract(scorecard_json, '$.scores.qualityOfLife') AS qualityOfLife, json_extract(scorecard_json, '$.promptVersion') AS promptVersion
      FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ key: string; type: unknown; audit: unknown; impact: unknown; qualityOfLife: unknown; promptVersion: unknown }>
    for (const row of rows) {
      const key = row.key
      const labels = typeof row.type === 'string' ? byType[row.type] : undefined
      const scores = typeof row.audit === 'number' && typeof row.impact === 'number' && typeof row.qualityOfLife === 'number'
        ? { audit: row.audit, impact: row.impact, qualityOfLife: row.qualityOfLife }
        : null
      if (!labels || !scores) continue
      // 2026-10-26: the bar reads the user-facing scores, as the tiles and the badges show them.
      if (!clearsImpactBadgeBar(userFacingScoresOf(row.key, row.promptVersion, scores))) continue
      const categories = labels.map((label) => employerImpactCategoryFromLabel(label)).filter((category): category is EmployerImpactCategory => Boolean(category))
      if (categories.length > 0) map.set(normalizeEmployerKey(key), categories)
    }
    addPurposeCategories(map)
    addStoredChips(map)
  } catch {
    // No scorecard config or store: the stored classifications alone.
  }
  return map
}

/**
 * 9.125.0 (the owner, 2026-10-26: "Re-set the bars to keep similar counts", then "Adopt it"): the category tiles' own bar, on the
 * user-facing scores, set so about as many employers list under a tile as before the 9.124.0 balance (845 of the 12,397 typed rows;
 * bar_recalibration.tsv). The impact badge's bar (EmployerBadgeEligibility.ts) is a separate bar and did not move. The function keeps
 * its first name (every tile path, the chips and the purpose categories, reads it).
 */
export const IMPACT_TILE_MIN_IMPACT_SCORE = 70.82
export const IMPACT_TILE_MIN_AVERAGE_SCORE = 85.82

/** The tile bar's verdict on user-facing scores (userFacingScoresOf: the display layer and the category balance applied). */
export function clearsImpactBadgeBar(shown: UserFacingScores): boolean {
  return shown.impact >= IMPACT_TILE_MIN_IMPACT_SCORE && (shown.audit + shown.qualityOfLife + shown.impact) / 3 >= IMPACT_TILE_MIN_AVERAGE_SCORE
}

/**
 * 9.122.0 (the owner, 2026-10-25), narrowed the same day ("Only good impact scorers (as before)"): the chips an evidence-scored
 * answer carries (impact.chips, hand answers' overlay merged in) stay stored for sorting and the chips guardrail, but a category
 * tile lists only employers that clear the impact badge's bar, so chips join the employer's categories only together with the
 * bar (the same one the type's categories use); a low-impact employer's chips never widen a tile. `none` never shows.
 */

/** The tile categories an employer's chips give: none unless it clears the bar. */
export function chipCategoriesForTiles(chips: unknown, clearsBar: boolean): EmployerImpactCategory[] {
  if (!clearsBar || !Array.isArray(chips)) return []
  return [...new Set(chips.filter((v): v is EmployerImpactCategory => typeof v === 'string' && isEmployerImpactCategory(v)))]
}

function addStoredChips(map: Map<string, EmployerImpactCategory[]>): void {
  const rows = getCacheDb().prepare(`SELECT employer_key AS key, json_extract(scorecard_json, '$.savedAtMs') AS saved,
      json_extract(scorecard_json, '$.answers.impact.chips') AS chips,
      json_extract(scorecard_json, '$.answers.impact.organisation_type') AS type,
      json_extract(scorecard_json, '$.scores.audit') AS audit, json_extract(scorecard_json, '$.scores.impact') AS impact,
      json_extract(scorecard_json, '$.scores.qualityOfLife') AS qualityOfLife, json_extract(scorecard_json, '$.promptVersion') AS promptVersion
      FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ key: string; saved: unknown; chips: unknown; type: unknown; audit: unknown; impact: unknown; qualityOfLife: unknown; promptVersion: unknown }>
  const hand = handAnswers()
  for (const row of rows) {
    if (!clearsImpactBadgeBar(userFacingScoresOf(row.key, row.promptVersion, row as never))) continue
    let chips: unknown = undefined
    try { chips = typeof row.chips === 'string' ? JSON.parse(row.chips) : undefined } catch { chips = undefined }
    const overlay = hand.get(row.key)
    const overlayChips = overlay && Number(overlay.savedAtMs) === Number(row.saved) ? overlay.answers.impact?.chips : undefined
    const list = chipCategoriesForTiles(Array.isArray(overlayChips) ? overlayChips : chips, true)
    if (list.length === 0) continue
    const key = normalizeEmployerKey(row.key)
    map.set(key, [...new Set([...(map.get(key) ?? []), ...list])])
  }
}

/**
 * 9.107.0 (the owner, 2026-10-23): an impact business (a manufacturer, utility, software firm, media firm, builder or health
 * plan) joins the category its checked purpose answer gives (category_balance.json purposeRules: CategoryBalanceLayer), at the
 * same impact badge bar as a type's employers (Impact with the balance). Only rows of the rules' types are read.
 */
function addPurposeCategories(map: Map<string, EmployerImpactCategory[]>): void {
  for (const row of purposeRows()) {
    const key = normalizeEmployerKey(row.key)
    if (!key || map.has(key)) continue
    const { audit, impact, qualityOfLife } = row.scores
    if (typeof audit !== 'number' || typeof impact !== 'number' || typeof qualityOfLife !== 'number') continue
    // 2026-10-26: the user-facing scores decide the bar; the purpose's category labels the tile.
    if (!clearsImpactBadgeBar(userFacingScoresOf(row.key, row.promptVersion, { audit, impact, qualityOfLife }))) continue
    const label = balanceFor(row.impact).category
    const category = label ? employerImpactCategoryFromLabel(label) : null
    if (category) map.set(key, [category])
  }
}

/**
 * 2026-11-05 (server health): the whole map is built by the apply layer and written to cache/impact_categories.json; the server only
 * reads that file. Building it reads every stored scorecard's JSON (~24,000 rows, hundreds of MB, 10-26 s on the event loop, a profile
 * of the live server: addStoredChips 26 s in 60 s) and the server did it every 5 minutes inside whichever search came next, which
 * froze searches for 13-160 s. Without the file (a layer that has not run yet) the server builds the map itself, as before.
 */
export function impactCategoriesFile(): string {
  return path.resolve(process.cwd(), 'cache', 'impact_categories.json')
}

export function buildEmployerImpactCategoryMap(): Map<string, EmployerImpactCategory[]> {
  ensureReadIndexes()
  const map = new Map([...loadEmployerImpactCategoryMap(), ...loadTypeCategoryMap()])
  // The owner, 2026-11-15 ("EducationSuperHighway impact 91%, no chips visible on the web client"): an employer with a rubric grade shows ITS rubric categories (rubricCategories.md), the real ones in the grader's order, with no score bar.
  // The older map above came from medal-era scorecards behind a badge bar (average 85.82) that hid the chips of most good employers. An employer graded with no real category shows none.
  if (rubricGradesActive()) {
    for (const key of rubricGradeKeys().keys) {
      const real = (rubricGradeOf(key)?.categories ?? []).filter((c): c is EmployerImpactCategory => isEmployerImpactCategory(c))
      const k = normalizeEmployerKey(key)
      if (real.length > 0) map.set(k, [...new Set(real)])
      else map.delete(k)
    }
  }
  return map
}

/** The apply layer's step: build the map and write the file (atomically). Returns how many employers have categories. */
export function writeImpactCategoriesFile(file = impactCategoriesFile()): number {
  const map = buildEmployerImpactCategoryMap()
  mkdirSync(path.dirname(file), { recursive: true })
  const tmp = `${file}.${process.pid}.tmp`
  writeFileSync(tmp, JSON.stringify({ builtAt: Date.now(), count: map.size, categories: Object.fromEntries(map) }))
  renameSync(tmp, file)
  return map.size
}

const FILE_CHECK_MS = 5_000
let fileMap: { mtimeMs: number; checkedAt: number; map: Map<string, EmployerImpactCategory[]> } | null = null
let fileOverride: string | null = null

/** The layer's file as a map (read again when it changes, checked at most every 5 s), or null when there is none. */
function readImpactCategoriesFile(): Map<string, EmployerImpactCategory[]> | null {
  const now = Date.now()
  if (fileMap && now - fileMap.checkedAt < FILE_CHECK_MS) return fileMap.map
  const file = fileOverride ?? impactCategoriesFile()
  try {
    const mtimeMs = statSync(file).mtimeMs
    if (fileMap && fileMap.mtimeMs === mtimeMs) {
      fileMap.checkedAt = now
      return fileMap.map
    }
    const parsed = JSON.parse(readFileSync(file, 'utf8')) as { categories?: Record<string, string[]> }
    const map = new Map<string, EmployerImpactCategory[]>()
    for (const [key, labels] of Object.entries(parsed.categories ?? {})) {
      const categories = labels.filter((label): label is EmployerImpactCategory => isEmployerImpactCategory(label))
      if (categories.length > 0) map.set(key, categories)
    }
    fileMap = { mtimeMs, checkedAt: now, map }
    return map
  } catch {
    if (fileMap) {
      fileMap.checkedAt = now   // being replaced or unreadable: the last good file stands
      return fileMap.map
    }
    return null
  }
}

/** For tests: read the categories from this file instead of cache/impact_categories.json (null: the default; clears what was read). */
export function setImpactCategoriesFileForTesting(file: string | null): void {
  fileOverride = file
  fileMap = null
  cachedAt = 0
}

/** Categories by employer: its organisation type's, else a classification the separate pass stored before 9.14.0. */
function getEmployerImpactCategoryMap(): Map<string, EmployerImpactCategory[]> {
  const fromFile = process.env.IMPACT_CATEGORIES_IN_PROCESS === '1' ? null : readImpactCategoriesFile()
  if (fromFile) return fromFile
  const now = Date.now()
  // Read again when a scorecard was saved or cleared since (scorecardGeneration; at most every 30 s while a re-score saves
  // many), else every CACHE_TTL_MS for the classifications (2026-10-17: every 15 s, ~11 s each time, held the server most
  // of the time).
  if (now - cachedAt > CACHE_TTL_MS || (cachedGeneration !== scorecardGeneration() && now - cachedAt > 30_000)) {
    cachedGeneration = scorecardGeneration()
    cachedMap = buildEmployerImpactCategoryMap()
    cachedAt = now
  }
  return cachedMap
}

export function getEmployerImpactCategoriesForJob(job: {
  company_name?: string
  scrapedEmployer?: { name?: string }
}): EmployerImpactCategory[] {
  const key = normalizeEmployerKey(job.scrapedEmployer?.name || job.company_name)
  if (!key) {
    return []
  }
  return getEmployerImpactCategoryMap().get(key) ?? []
}
