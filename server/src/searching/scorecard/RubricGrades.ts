/**
 * Rubric grades (the owner, 2026-11-05: the medal-based scores are retired in favour of a rubric, rubricGrading.md).
 *
 * An employer's three scores (Impact, Quality of Life, Organisation Health) are the numbers a Haiku worker graded from its three
 * summaries by the rubric, filed with python/rubric/rubric_db.py (file) and written, by its export, to cache/rubric_grades.json.
 * The server only reads that file (it never writes a grade, like every score: server-display-only). Search filters, ranks and the
 * search index's score levels, the tiles and the scoring window all take the rubric grade in place of the medal-derived score when
 * the employer has one (SearchCompanyAiUnified.getEffectiveUnifiedCompanyAiScores); an employer without one keeps its stored score
 * until it is graded. An employer with a grade is also shown whatever pipeline version its summaries came from (UnloadedEmployers.ts):
 * the version only ever said whose medals to trust, and the medals no longer decide the scores.
 *
 * RUBRIC_SCORES=0 switches this off (the stored medal scores show again), for comparing and for an emergency.
 */
import { readFileSync, statSync } from 'node:fs'
import path from 'node:path'
import { canonicalEmployerName, isEmployerNameAliasingEnabled } from '../../scraping/core/EmployerNameAlias.js'

export interface RubricGrade {
  impact: number
  qol: number
  org: number
  overall: number
  hide: number
  version: string
  rubricHash: string
  why: string
  source: string
  pipelineVersion: string
  gradedAt: number
  /** The three category types (rubricCategories.md): real categories first, padded with `none`; absent until categorised. */
  categories?: string[]
}

export interface RubricGradesFile {
  rubricVersion: string
  rubricHash: string
  exportedAt: number
  count: number
  grades: Record<string, RubricGrade>
  order: string[]
  orderAfter: string[]
}

const CHECK_MS = 5_000
let loaded: { mtimeMs: number; checkedAt: number; file: RubricGradesFile | null; grades: Map<string, RubricGrade> } | null = null
let injected: Map<string, RubricGrade> | null = null
const listeners = new Set<(addedKeys: string[]) => void>()

/**
 * Runs (deferred, never inside a lookup) with the employer keys that have a grade now and had none before, when the export changes while the
 * server is up: the employer cache adds those employers to its in-memory index, which it builds only at start (ScrapedEmployerCache.ts).
 */
export function onRubricGradesAdded(listener: (addedKeys: string[]) => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

/** canonical company name -> graded key, for a spelling of the employer that has no grade of its own ("X Inc." for the graded "X"). */
let canonCache: { grades: Map<string, RubricGrade>; canon: Map<string, string> } | null = null
function canonicalIndex(grades: Map<string, RubricGrade>): Map<string, string> {
  if (canonCache && canonCache.grades === grades) return canonCache.canon
  const canon = new Map<string, string>()
  for (const key of grades.keys()) {
    const c = canonicalEmployerName(key)
    if (!c) continue
    const have = canon.get(c)
    if (have === undefined || key.length < have.length) canon.set(c, key)   // the plainest spelling stands for the group
  }
  canonCache = { grades, canon }
  return canon
}

export function rubricGradesFilePath(): string {
  return path.resolve(process.cwd(), 'cache', 'rubric_grades.json')
}

export function rubricScoresEnabled(): boolean {
  return process.env.RUBRIC_SCORES !== '0'
}

const keyOf = (name: string | null | undefined): string => String(name ?? '').trim().toLowerCase()

function load(): Map<string, RubricGrade> {
  if (injected) return injected
  const now = Date.now()
  if (loaded && now - loaded.checkedAt < CHECK_MS) return loaded.grades
  const file = rubricGradesFilePath()
  try {
    const mtimeMs = statSync(file).mtimeMs
    if (loaded && loaded.mtimeMs === mtimeMs) {
      loaded.checkedAt = now
      return loaded.grades
    }
    const parsed = JSON.parse(readFileSync(file, 'utf8')) as RubricGradesFile
    const grades = new Map<string, RubricGrade>(Object.entries(parsed.grades ?? {}))
    const before = loaded?.grades
    loaded = { mtimeMs, checkedAt: now, file: parsed, grades }
    if (before && listeners.size > 0) {
      // New grades, and re-graded employers (their summaries were rewritten: the employer cache re-reads their row).
      const added = [...grades.entries()].filter(([k, g]) => !before.has(k) || before.get(k)?.gradedAt !== g.gradedAt).map(([k]) => k)
      if (added.length > 0) setImmediate(() => { for (const listener of listeners) { try { listener(added) } catch (error) { console.warn('[RubricGrades] listener failed:', error) } } })
    }
    return grades
  } catch {
    // No export yet (or it is being replaced): the last good one stands, else no grades.
    if (loaded) {
      loaded.checkedAt = now
      return loaded.grades
    }
    loaded = { mtimeMs: 0, checkedAt: now, file: null, grades: new Map() }
    return loaded.grades
  }
}

/**
 * The employer's rubric grade by its name or employer key (case and spaces ignored), or undefined. An exact match only: this is called
 * for every employer every search ranks (hundreds of thousands), so it does no name normalising (2026-11-05: a canonical-name fallback
 * here made rating-sorted searches block the event loop for minutes).
 */
export function rubricGradeOf(name: string | null | undefined): RubricGrade | undefined {
  if (!rubricScoresEnabled()) return undefined
  const grades = load()
  if (grades.size === 0) return undefined
  return grades.get(keyOf(name))
}

/**
 * True when rubric scores are on and the export holds grades: from then on an employer WITHOUT a grade is unscored (the owner, 2026-11-09: "employers with
 * no rubric grade [ranked] above employers with rubric scores. This should absolutely never happen"). Its old medal-pipeline numbers are never shown or ranked.
 */
export function rubricGradesActive(): boolean {
  return rubricScoresEnabled() && load().size > 0
}

/**
 * The grade for a spelling of a graded company ("X Inc." for the graded "X"), for one-off lookups only (the scoring window). Search
 * does not need it: the employer cache ranks a company's graded spelling first (ScrapedEmployerCache aliasRank).
 */
export function rubricGradeOfSpelling(name: string | null | undefined): RubricGrade | undefined {
  const exact = rubricGradeOf(name)
  if (exact || !rubricScoresEnabled() || !isEmployerNameAliasingEnabled()) return exact
  const grades = load()
  const c = canonicalEmployerName(name)
  const key = c ? canonicalIndex(grades).get(c) : undefined
  return key === undefined ? undefined : grades.get(key)
}

let spellingMemo: { grades: Map<string, RubricGrade>; keys: Map<string, string | null> } | null = null
/**
 * The graded employer key a name stands for, when the name itself has no grade ("Roblox Corporation" for the graded "Roblox"), else undefined.
 * Remembered per name until the grades change, so it is cheap enough for the hide check, which runs for every job a search returns.
 */
export function rubricSpellingKeyOf(name: string | null | undefined): string | undefined {
  if (!rubricScoresEnabled() || !isEmployerNameAliasingEnabled()) return undefined
  const grades = load()
  if (!spellingMemo || spellingMemo.grades !== grades) spellingMemo = { grades, keys: new Map() }
  const raw = keyOf(name)
  let found = spellingMemo.keys.get(raw)
  if (found === undefined) {
    found = null
    if (raw && !grades.has(raw)) {
      const c = canonicalEmployerName(name)
      const key = c ? canonicalIndex(grades).get(c) : undefined
      if (key !== undefined && key !== raw) found = key
    }
    spellingMemo.keys.set(raw, found)
  }
  return found ?? undefined
}

/** The employer keys that have a grade, and a stamp that changes when the set can have (for caches built from it). */
let keysCache: { grades: Map<string, RubricGrade>; keys: ReadonlySet<string> } | null = null
const NO_KEYS: ReadonlySet<string> = new Set()
export function rubricGradeKeys(): { keys: ReadonlySet<string>; stamp: string } {
  if (!rubricScoresEnabled()) return { keys: NO_KEYS, stamp: 'off' }
  const grades = load()
  if (!keysCache || keysCache.grades !== grades) keysCache = { grades, keys: new Set(grades.keys()) }
  return { keys: keysCache.keys, stamp: `${injected ? 'inj' : loaded?.mtimeMs ?? 0}:${grades.size}` }
}

/** The export as it was last read (its version, hash and orders), for the guardrails and the dev tools. */
export function rubricGradesFile(): RubricGradesFile | null {
  load()
  return loaded?.file ?? null
}

export function rubricGradeCount(): number {
  return load().size
}

/** For tests: these grades by employer key (or null: read the file again). */
export function setRubricGradesForTesting(grades: Record<string, RubricGrade> | null): void {
  injected = grades ? new Map(Object.entries(grades).map(([k, v]) => [keyOf(k), v])) : null
  loaded = null
}
