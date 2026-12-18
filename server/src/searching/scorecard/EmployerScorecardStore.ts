import { getCacheDb } from '../../database/connection.js'
import type { EvidenceSource, ScorecardAnswers, ScorecardScores } from './CompanyScorecard.js'
import { presentSourceDates } from './SourceDates.js'
import { researchSiteRulesOn, siteBlocked } from './ResearchSites.js'
import { ensureLegalColumns, stopIfSavedBehindCheck } from './LegalChecks.js'
import { isUnloadedEmployer, unloadedEmployerKeys } from './UnloadedEmployers.js'
import { answerPipelineVersion, ensureVersionColumns, loadedWeightsVersion, PIPELINE_COLUMN, WEIGHTS_COLUMN, type VersionsDb } from './ScoringVersions.js'

// Each employer's scorecard from company-AI prompt 8.0+, kept beside its record in scraped_employer_cache (its own
// columns, like the classification's): the answers after the citation check, the scores and red flags they gave, and
// the numbered sources the summaries' [n] citations point to. For the advanced scorecard UI to come; the scores
// themselves also go into the record's usual fields (SearchCompanyAiUnified.ts).

export interface EmployerScorecard {
  promptVersion: string
  scorecardVersion: string
  answers: ScorecardAnswers
  /**
   * The answers as first saved, kept once a source they cite turned out to be on a site research may not use
   * (ResearchSites.ts): `answers` is then these checked again without such sources, and lifting a block brings them back.
   */
  answersAsSaved?: ScorecardAnswers
  /**
   * 9.18.0: `answers` (and `sources`) have the employer's hand answers merged in (HandAnswers.ts); `answersAsSaved` is then
   * the model's answers as gated.
   */
  handApplied?: boolean
  scores: ScorecardScores
  sources: EvidenceSource[]
  /** Answers or tags dropped by the citation check. */
  dropped: number
  /** How many results each evidence section of the prompt held (web-search topics and public records), by title. */
  checked?: Record<string, number>
  /** The model's own direct numbers from the same answer (kept for comparison, not shown). */
  direct?: { companyQuality: number; redFlags: number; impactScore: number; employeeQualityOfLifeScore: number }
  /** The passage of each cited source an answer rests on, matched when it was saved (Citations.citationPassages, 2026-10-05). */
  passages?: Record<string, Record<string, string>>
  /**
   * The first 2,000 characters of the item the legal answer cites (CompanyScorecard.legalTextOf), for the live site's hide
   * rule only (RedFlagHiding.ts, 9.2.4): never served, as the citations drawer shows a 500-character excerpt.
   */
  legalText?: { n: number; text: string }
  savedAtMs: number
}

let columnsReady = false
let generation = 0

/** Bumped whenever a scorecard is saved or cleared: readers that cache over all scorecards (RedFlagHiding.ts) read again. */
export function scorecardGeneration(): number {
  return generation
}

// The employer each generation step changed, so a reader keyed on the generation can redo just those (RedFlagHiding's
// list was rebuilt from all ~7,500 scorecards, ~7.5 s, after every save: 2026-10-17). The latest MAX_CHANGES only.
const MAX_CHANGES = 50_000
let changedKeys: string[] = []
let changedFrom = 0   // the generation changedKeys[0] moved to (from changedFrom - 1)

function noteChange(employerKey: string): void {
  if (changedKeys.length === 0) changedFrom = generation
  changedKeys.push(employerKey)
  if (changedKeys.length > MAX_CHANGES) {
    changedKeys = changedKeys.slice(changedKeys.length - MAX_CHANGES)
    changedFrom = generation - changedKeys.length + 1
  }
}

/** The employers changed after generation `since`, or null when that's further back than kept (read everything again). */
export function scorecardsChangedSince(since: number): string[] | null {
  if (since >= generation) return []
  if (changedKeys.length === 0 || since + 1 < changedFrom) return null
  return changedKeys.slice(since + 1 - changedFrom)
}

function ensureScorecardColumns(): void {
  if (columnsReady) {
    return
  }
  const db = getCacheDb()
  const columns = new Set((db.prepare('PRAGMA table_info(scraped_employer_cache)').all() as Array<{ name?: string }>).map((c) => String(c.name ?? '')))
  if (!columns.has('scorecard_json')) {
    db.exec("ALTER TABLE scraped_employer_cache ADD COLUMN scorecard_json TEXT NOT NULL DEFAULT ''")
  }
  if (!columns.has('scorecard_prompt_version')) {
    db.exec("ALTER TABLE scraped_employer_cache ADD COLUMN scorecard_prompt_version TEXT NOT NULL DEFAULT ''")
  }
  // The employers with a scorecard (listEmployerScorecardKeys) without reading 279k rows of summaries: that took ~13 s of
  // each start (2026-10-17). Built once.
  db.exec("CREATE INDEX IF NOT EXISTS scraped_employer_cache_with_scorecard ON scraped_employer_cache (employer_key) WHERE scorecard_json != ''")
  // 2026-10-24: the pipeline version the answer is on and the weights version that scored it (ScoringVersions.ts).
  ensureVersionColumns(db as unknown as VersionsDb)
  // 2026-10-25: the legal double check's columns (LegalChecks.ts).
  ensureLegalColumns(db as unknown as VersionsDb)
  columnsReady = true
}

/**
 * How a save stamps the scorecard's versions (ScoringVersions.ts): by default the pipeline version of its answer
 * (`pipelineVersion`, the applying batch item's, when given; else derived) and the weights that score now, since a save
 * carries scores just computed. `keep` leaves both as stored, for a save that changes no score (RedFlagHiding's legal text).
 */
export interface ScorecardVersionStamp { pipelineVersion?: string | null; weightsVersion?: string; keep?: boolean }

/** Saves an employer's scorecard (its record must exist: the scores are saved to it first), stamped with its versions. */
export function saveEmployerScorecard(employerKey: string, scorecard: EmployerScorecard, stamp: ScorecardVersionStamp = {}): void {
  sourcesCache.delete(employerKey)
  leanOnlyCache.delete(employerKey)
  generation += 1
  noteChange(employerKey)
  ensureScorecardColumns()
  const db = getCacheDb()
  if (stamp.keep) {
    db.prepare('UPDATE scraped_employer_cache SET scorecard_json = ?, scorecard_prompt_version = ? WHERE employer_key = ?')
      .run(JSON.stringify(scorecard), scorecard.promptVersion, employerKey)
    return
  }
  const pipeline = answerPipelineVersion(employerKey, scorecard.savedAtMs, { itemVersion: stamp.pipelineVersion, db: db as unknown as VersionsDb })
  const weights = stamp.weightsVersion ?? loadedWeightsVersion()
  db.prepare(`UPDATE scraped_employer_cache SET scorecard_json = ?, scorecard_prompt_version = ?, ${PIPELINE_COLUMN} = ?, ${WEIGHTS_COLUMN} = ? WHERE employer_key = ?`)
    .run(JSON.stringify(scorecard), scorecard.promptVersion, pipeline, weights, employerKey)
  // The release server stops when a newer score than the employer's legal double check arrives (LegalChecks.ts).
  stopIfSavedBehindCheck(employerKey, scorecard.savedAtMs)
}

/** An employer's stored scorecard versions ('' each when unstamped), or null without a scorecard. */
export function getEmployerScorecardVersions(employerKey: string): { pipelineVersion: string; weightsVersion: string } | null {
  ensureScorecardColumns()
  const row = getCacheDb().prepare(`SELECT ${PIPELINE_COLUMN} AS p, ${WEIGHTS_COLUMN} AS w FROM scraped_employer_cache WHERE employer_key = ? AND scorecard_json != ''`)
    .get(employerKey) as { p?: string; w?: string } | undefined
  return row ? { pipelineVersion: String(row.p ?? ''), weightsVersion: String(row.w ?? '') } : null
}

/** Every stored scorecard's weights version, by employer key (the re-score's stamp reads it once). */
export function listScorecardWeightsVersions(): Map<string, string> {
  ensureScorecardColumns()
  const rows = getCacheDb().prepare(`SELECT employer_key, ${WEIGHTS_COLUMN} AS w FROM scraped_employer_cache WHERE scorecard_json != ''`).all() as Array<{ employer_key: string; w?: string }>
  const left = unloadedEmployerKeys()
  return new Map(rows.filter((row) => !left.has(row.employer_key)).map((row) => [row.employer_key, String(row.w ?? '')]))
}

/** Stamps the weights version alone: the stored scores were checked equal to those the current weights give. */
export function setScorecardWeightsVersion(employerKey: string, weightsVersion: string): void {
  ensureScorecardColumns()
  getCacheDb().prepare(`UPDATE scraped_employer_cache SET ${WEIGHTS_COLUMN} = ? WHERE employer_key = ? AND scorecard_json != ''`).run(weightsVersion, employerKey)
}

/** Removes an employer's scorecard (its AI answer was dropped, to be asked again). */
export function clearEmployerScorecard(employerKey: string): void {
  sourcesCache.delete(employerKey)
  leanOnlyCache.delete(employerKey)
  generation += 1
  noteChange(employerKey)
  ensureScorecardColumns()
  getCacheDb().prepare(`UPDATE scraped_employer_cache SET scorecard_json = '', scorecard_prompt_version = '', ${PIPELINE_COLUMN} = '', ${WEIGHTS_COLUMN} = '' WHERE employer_key = ?`).run(employerKey)
}

/** The employers with a scorecard (their keys). */
export function listEmployerScorecardKeys(): string[] {
  ensureScorecardColumns()
  const left = unloadedEmployerKeys()
  return (getCacheDb().prepare("SELECT employer_key FROM scraped_employer_cache WHERE scorecard_json != ''").all() as Array<{ employer_key: string }>)
    .map((row) => row.employer_key).filter((key) => !left.has(key))
}

// ── Citations for the UI ─────────────────────────────────────────────────────────────────────────
/** A source a summary cites as [n]: shown in the citation popovers (client Citations.tsx). */
export type CitationSource = EvidenceSource

const CITATION = /\[(\d+(?:\s*,\s*\d+)*)\]/g
// Each employer's numbered sources, and when and from which prompt its scorecard came, read once (a page of results
// asks for the same employers again and again).
const SOURCES_CACHE_LIMIT = 5000
interface ScorecardFacts { sources: EvidenceSource[]; savedAtMs: number; promptVersion: string }
const sourcesCache = new Map<string, ScorecardFacts>()

/** The sources stored with a lean-pipeline answer, or null (no row, or the table does not exist yet). */
export function leanCitations(employerKey: string): EvidenceSource[] | null {
  try {
    const row = getCacheDb().prepare('SELECT sources_json FROM employer_citations WHERE employer_key = ?').get(employerKey) as { sources_json?: string } | undefined
    if (!row?.sources_json) return null
    const parsed = JSON.parse(row.sources_json) as EvidenceSource[]
    if (!Array.isArray(parsed) || parsed.length === 0) return null
    // The owner, 2026-11-16: the search date (Parallel's publish_date) is the popup's date. The owner, 2026-11-23 ("show both dates"): a date the page TEXT states (datedFromText, or the latest date in the
    // title and excerpt) is shown beside it as the page text date, and placeholder search dates are dropped: SourceDates.presentSourceDates, applied in scorecardFacts to every source.
    return parsed
  } catch {
    return null
  }
}

function scorecardFacts(employerKey: string): ScorecardFacts {
  const cached = sourcesCache.get(employerKey)
  if (cached) return cached
  const scorecard = getEmployerScorecard(employerKey)
  // 2026-11-06: summaries written by the lean pipeline cite the search results stored with them (employer_citations, written by
  // python/lean/lean_db.py publish); those numbers win over an older scorecard's, which numbered a different set of sources.
  const facts = { sources: (leanCitations(employerKey) ?? scorecard?.sources ?? []).map((source) => presentSourceDates(source)), savedAtMs: Number(scorecard?.savedAtMs ?? 0), promptVersion: String(scorecard?.promptVersion ?? '') }
  if (sourcesCache.size >= SOURCES_CACHE_LIMIT) sourcesCache.delete(sourcesCache.keys().next().value as string)
  sourcesCache.set(employerKey, facts)
  return facts
}

/**
 * The sources alone. An employer with lean citations needs nothing from its stored scorecard (those numbers win, see
 * scorecardFacts), so the scorecard (tens of kilobytes of JSON an employer) is not read or parsed for them
 * (2026-12-02: go green's citation check spent most of its 84 s there).
 */
const leanOnlyCache = new Map<string, EvidenceSource[]>()

function scorecardSources(employerKey: string): EvidenceSource[] {
  const whole = sourcesCache.get(employerKey)
  if (whole) return whole.sources
  const kept = leanOnlyCache.get(employerKey)
  if (kept) return kept
  const lean = leanCitations(employerKey)
  if (!lean) return scorecardFacts(employerKey).sources
  const sources = lean.map((source) => presentSourceDates(source))
  if (leanOnlyCache.size >= SOURCES_CACHE_LIMIT) leanOnlyCache.delete(leanOnlyCache.keys().next().value as string)
  leanOnlyCache.set(employerKey, sources)
  return sources
}

/**
 * When an employer's summaries were written (the day, YYYY-MM-DD) and by which prompt, for the line under them; undefined
 * without summaries (no database read) or without a scorecard.
 */
export function summaryProvenance(employerName: unknown, summaries: readonly string[]): { evaluatedAt: string; promptVersion: string } | undefined {
  const key = String(employerName ?? '').trim().toLowerCase()
  if (!key || !summaries.some((text) => String(text ?? '').trim())) return undefined
  const { savedAtMs, promptVersion } = scorecardFacts(key)
  return savedAtMs > 0 ? { evaluatedAt: new Date(savedAtMs).toISOString().slice(0, 10), promptVersion } : undefined
}

/** A review site's page about an employer, for "read more about this employer on Indeed" (the owner's ask, 2026-10-05). */
export interface ReviewLink { site: string; url: string }
const REVIEW_SITES: Array<[RegExp, string]> = [
  [/(^|\.)indeed\./, 'Indeed'], [/(^|\.)glassdoor\./, 'Glassdoor'], [/(^|\.)comparably\.com$/, 'Comparably'],
  [/(^|\.)kununu\.com$/, 'kununu'], [/(^|\.)ambitionbox\.com$/, 'AmbitionBox'], [/(^|\.)teamblind\.com$/, 'Blind'],
  [/(^|\.)careerbliss\.com$/, 'CareerBliss'],
]

/**
 * The employer's own pages on review sites that its research found (each site's main review page, the first of each);
 * undefined when none. The page adds a search on Indeed and Glassdoor for the sites missing.
 */
export function reviewLinks(employerName: unknown): ReviewLink[] | undefined {
  const key = String(employerName ?? '').trim().toLowerCase()
  if (!key) return undefined
  const found = new Map<string, ReviewLink>()
  for (const source of scorecardSources(key)) {
    const site = REVIEW_SITES.find(([pattern]) => pattern.test(String(source.domain ?? '').toLowerCase()))?.[1]
    if (!site || found.has(site) || source.reviewKind !== 'main' || !/^https?:\/\//i.test(source.url) || siteBlocked(source.url)) continue
    found.set(site, { site, url: source.url })
  }
  return found.size > 0 ? [...found.values()] : undefined
}

/**
 * The sources an employer's summaries cite, for the citation popovers; undefined when the summaries cite none (older
 * prompts, or score-only records without their texts), so no database read is made for them.
 */
export function citedSources(employerName: unknown, summaries: readonly string[]): CitationSource[] | undefined {
  const cited = new Set<number>()
  for (const text of summaries) {
    for (const match of String(text ?? '').matchAll(CITATION)) {
      for (const n of match[1].split(',')) cited.add(Number(n.trim()))
    }
  }
  return citedSourcesByNumber(employerName, cited)
}

/** Of an employer's numbered sources, the ones numbered in `cited` that the popovers may link to (web pages, allowed sites). */
export function pickCitedSources(sources: readonly CitationSource[], cited: ReadonlySet<number>): CitationSource[] {
  // A web page links; a source kept without an address (a court docket or news item saved with its domain and title only) is still shown, as plain text.
  return sources.filter((source) => cited.has(source.n) && (/^https?:\/\//i.test(source.url) || (!source.url && Boolean(source.domain) && Boolean(source.title))) && !siteBlocked(source.url || source.domain))
}

/**
 * The sources `citedSources` gives for summaries citing exactly these numbers. A results page sends only the numbers of
 * the sources it cites (socketPage.ts forClient), and a citation popover asks for these when it opens
 * (ioOnEmployerSources.ts): the same numbers give the same sources, in the same order.
 */
export function citedSourcesByNumber(employerName: unknown, cited: ReadonlySet<number>): CitationSource[] | undefined {
  const key = String(employerName ?? '').trim().toLowerCase()
  if (cited.size === 0 || !key) return undefined
  // Only the sources returned get their dates presented (presentSourceDates reads title and excerpt; it never changes a number, address, domain or title, which are all pickCitedSources looks at): go green asks this of
  // all 29,000 employers and was presenting about 1.9 million sources to learn which numbers exist (2026-12-02).
  const whole = sourcesCache.get(key)
  const sources: CitationSource[] = whole ? pickCitedSources(whole.sources, cited)
    : pickCitedSources(leanCitations(key) ?? getEmployerScorecard(key)?.sources ?? [], cited).map((source) => presentSourceDates(source as EvidenceSource))
  return sources.length > 0 ? sources : undefined
}

/**
 * A summary without its citations of sources on sites research may not use (ResearchSites.ts, the user's rule of
 * 2026-10-03): those numbers leave their brackets, and a sentence that cited only such sources is dropped, since nothing
 * we may use backs it. Pure; `blocked` holds the numbers to drop.
 */
export function dropBlockedCitations(text: string, blocked: ReadonlySet<number>): string {
  if (blocked.size === 0 || !text.includes('[')) return text
  return text.split('\n').map((line) => {
    const sentences = line.split(/(?<=[.!?](?:\s*\[\d+(?:\s*,\s*\d+)*\])*)\s+(?=\S)/)
    const kept: string[] = []
    for (const sentence of sentences) {
      let cited = 0
      let left = 0
      const rewritten = sentence.replace(CITATION, (_, numbers: string) => {
        const all = numbers.split(',').map((n) => Number(n.trim()))
        const remaining = all.filter((n) => !blocked.has(n))
        cited += all.length
        left += remaining.length
        return remaining.length > 0 ? `[${remaining.join(', ')}]` : ''
      })
      if (cited > 0 && left === 0) continue
      kept.push(rewritten.replace(/\s+([.,;:!?])/g, '$1'))
    }
    return kept.join(' ')
  }).join('\n').trim()
}

/** An employer's summary as shown: without citations of blocked sites (dropBlockedCitations). */
export function withoutBlockedCitations(employerName: unknown, text: string): string {
  if (!text || !text.includes('[')) return text
  const key = String(employerName ?? '').trim().toLowerCase()
  if (!key || !researchSiteRulesOn()) return text   // with the site rules off nothing is blocked: no need to read the sources
  const blocked = new Set(scorecardSources(key).filter((source) => siteBlocked(source.url || source.domain)).map((source) => source.n))
  return dropBlockedCitations(text, blocked)
}

export function getEmployerScorecard(employerKey: string): EmployerScorecard | null {
  if (isUnloadedEmployer(employerKey)) return null   // an out-of-date pipeline version: as if never scored (UnloadedEmployers.ts)
  ensureScorecardColumns()
  const row = getCacheDb().prepare('SELECT scorecard_json FROM scraped_employer_cache WHERE employer_key = ?').get(employerKey) as { scorecard_json?: string } | undefined
  const text = String(row?.scorecard_json ?? '').trim()
  if (!text) {
    return null
  }
  try {
    return JSON.parse(text) as EmployerScorecard
  } catch {
    return null
  }
}
