import * as path from 'path'
import { fileURLToPath } from 'url'
import type { ScrapedEmployer } from './ScrapedEmployer.js'
import type { ScrapedJob } from './ScrapedJob.js'
import {
  canonicalEmployerName,
  employerHasAnyAiData,
  isEmployerNameAliasingEnabled,
  setEmployerSummaryLengths,
  type EmployerSummaryLengths,
} from './EmployerNameAlias.js'
import { CacheHandler } from '../../utils/CacheHandler.js'
import { isSqlOnlyCacheLoadingEnabled } from '../../utils/SqlOnlyCacheLoading.js'
import {
  countScrapedEmployerCacheRows,
  deleteScrapedEmployerCacheRow,
  readAllScrapedEmployerCacheRows,
  readScrapedEmployerAiFacts,
  readScrapedEmployerAiPrompt,
  readScrapedEmployerCacheName,
  readScrapedEmployerCacheRow,
  upsertScrapedEmployerCacheRow,
  type ScrapedEmployerAiFactsRow,
  type ScrapedEmployerCacheRow,
} from '../../database/CacheDatabase.js'
import { redactPeople } from '../../searching/scorecard/PeopleRedaction.js'
import { onRubricGradesAdded, rubricGradeOf } from '../../searching/scorecard/RubricGrades.js'
import { searchResultsWording } from '../../searching/scorecard/SearchResultsWording.js'
import { withIdentityLead } from '../../searching/scorecard/IdentityLead.js'

// Redacted summaries by their text: an employer's summaries are read on every page of results.
const redactedSummaries = new Map<string, string>()
function withoutPeople(summary: string, employer: string): string {
  if (!summary) return summary
  const key = `${employer}\u0000${summary}`
  let redacted = redactedSummaries.get(key)
  if (redacted === undefined) {
    // ... and "in the search results", never "in the evidence" (SearchResultsWording.ts, 2026-10-19).
    redacted = searchResultsWording(redactPeople(summary, employer).text)
    if (redactedSummaries.size >= 20_000) redactedSummaries.delete(redactedSummaries.keys().next().value!)
    redactedSummaries.set(key, redacted)
  }
  return redacted
}

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const CACHE_FILE = path.resolve(moduleDir, '../../cache/scrapedemployers.json')
const cacheHandler = new CacheHandler(CACHE_FILE)
export const DEFAULT_COMPANY_PROMPT_VERSION = '1.0'

interface CachedScrapedEmployer {
  employer: ScrapedEmployer
  timestamp?: number
}

// Employers live in SQLite (scraped_employer_cache); memory holds only what every lookup needs: which
// employers have AI data (a small share of all rows — the rest are bare names) and which spelling of a
// company the others alias to. Full records, with their AI summaries, are read when asked for and
// kept in a small LRU; prompts are never kept in memory.
const RECORD_CACHE_LIMIT = 5_000

/** An employer with AI data, as kept in memory: its scores and summary lengths, no texts. */
interface AiEmployerFacts {
  name: string
  canonical: string
  aiScore: number
  aiRedFlagScore: number
  aiImpactScore: number
  employeeQolScore: number
  summaryLengths: EmployerSummaryLengths
  locationFallback: string
  promptVersion: string
}

function factsFromRow(row: ScrapedEmployerAiFactsRow): AiEmployerFacts {
  return {
    name: row.name,
    canonical: canonicalEmployerName(row.name),
    aiScore: row.aiScore,
    aiRedFlagScore: row.aiRedFlagScore,
    aiImpactScore: row.aiImpactScore,
    employeeQolScore: row.employeeQolScore,
    summaryLengths: {
      ai_summary: row.aiSummaryLength,
      ai_red_flag_summary: row.aiRedFlagSummaryLength,
      ai_impact_summary: row.aiImpactSummaryLength,
      employeeQualityOfLifeSummary: row.employeeQolSummaryLength,
    },
    locationFallback: row.locationFallback,
    promptVersion: row.promptVersion,
  }
}

function factsFromEmployer(employer: ScrapedEmployer): AiEmployerFacts {
  const length = (value: unknown) => String(value ?? '').trim().length
  return factsFromRow({
    employerKey: '',
    name: employer.name,
    aiScore: Number(employer.ai_score) || 0,
    aiRedFlagScore: Number(employer.ai_red_flag_score) || 0,
    aiImpactScore: Number(employer.ai_impact_score) || 0,
    employeeQolScore: Number(employer.employeeQualityOfLifeScore) || 0,
    aiSummaryLength: length(employer.ai_summary),
    aiRedFlagSummaryLength: length(employer.ai_red_flag_summary),
    aiImpactSummaryLength: length(employer.ai_impact_summary),
    employeeQolSummaryLength: length(employer.employeeQualityOfLifeSummary),
    locationFallback: String(employer.location_fallback ?? ''),
    promptVersion: String(employer.promptVersion ?? ''),
    maybeBuiltInLeak: false,
  })
}

/** Same order as EmployerNameAlias.isBetterAliasEmployer: more AI sections, then newer prompt. */
function aliasRank(facts: AiEmployerFacts): number {
  const lengths = facts.summaryLengths
  const audit = facts.aiScore > 0 || facts.aiRedFlagScore > 0 || lengths.ai_summary > 0 || lengths.ai_red_flag_summary > 0
  const impact = facts.aiImpactScore > 0 || lengths.ai_impact_summary > 0
  const qualityOfLife = facts.employeeQolScore > 0 || lengths.employeeQualityOfLifeSummary > 0
  // A spelling with a rubric grade is the company's best record (2026-11-05): search shows its grade, not that of an older spelling.
  const graded = rubricGradeOf(facts.name) ? 100_000 : 0
  return graded + (Number(audit) + Number(impact) + Number(qualityOfLife)) * 1000 + (Number.parseFloat(facts.promptVersion) || 0)
}

/** A score-only record: every score and setting, the summaries left empty (their lengths recorded). */
function scoresOnlyEmployer(facts: AiEmployerFacts): ScrapedEmployer {
  const employer: ScrapedEmployer = {
    name: facts.name,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_score: facts.aiScore,
    ai_red_flag_score: facts.aiRedFlagScore,
    ai_impact_summary: '',
    ai_impact_score: facts.aiImpactScore,
    employeeQualityOfLifeScore: facts.employeeQolScore,
    employeeQualityOfLifeSummary: '',
    location_fallback: facts.locationFallback,
    promptVersion: facts.promptVersion?.trim() || DEFAULT_COMPANY_PROMPT_VERSION,
  }
  setEmployerSummaryLengths(employer, facts.summaryLengths)
  return employer
}


function employerFromRow(row: ScrapedEmployerCacheRow): ScrapedEmployer {
  return sanitizeBuiltInContamination({
    name: row.name,
    ai_summary: row.aiSummary,
    ai_red_flag_summary: row.aiRedFlagSummary,
    ai_score: row.aiScore,
    ai_red_flag_score: row.aiRedFlagScore,
    ai_impact_summary: row.aiImpactSummary,
    ai_impact_score: row.aiImpactScore,
    employeeQualityOfLifeScore: row.employeeQolScore,
    employeeQualityOfLifeSummary: row.employeeQolSummary,
    location_fallback: row.locationFallback,
    promptVersion: row.promptVersion,
  })
}

function isGenericBuiltInEmployerName(name: string | undefined | null): boolean {
  return /^built\s*in(?:\b|healthtech\b|greentech\b|social\s+impact\b)/i.test(String(name ?? '').trim())
}

function sanitizeBuiltInContamination(employer: ScrapedEmployer): ScrapedEmployer {
  if (isGenericBuiltInEmployerName(employer.name)) {
    return employer
  }

  const summary = String(employer.ai_summary ?? '').trim()
  const impactSummary = String(employer.ai_impact_summary ?? '').trim()
  const qualitySummary = String(employer.employeeQualityOfLifeSummary ?? '').trim()

  const hasBuiltInLeak =
    /^built\s*in\b/i.test(summary)
    || /^built\s*in\b/i.test(impactSummary)
    || /^built\s*in\b/i.test(qualitySummary)
    || /\bnot built\s*in\b/i.test(qualitySummary)

  if (!hasBuiltInLeak) {
    return employer
  }

  return {
    ...employer,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_score: 0,
    ai_red_flag_score: 0,
    ai_impact_summary: '',
    ai_impact_score: 0,
    employeeQualityOfLifeScore: 0,
    employeeQualityOfLifeSummary: '',
  }
}

type EmployerSavedListener = (employer: ScrapedEmployer) => void
const employerSavedListeners = new Set<EmployerSavedListener>()

/** Runs after an employer record (e.g. its new AI scores) is saved; returns an unsubscribe function. */
export function onEmployerSaved(listener: EmployerSavedListener): () => void {
  employerSavedListeners.add(listener)
  return () => employerSavedListeners.delete(listener)
}

export class ScrapedEmployerCache {
  /** Employers with AI data, by key (lower-cased name). */
  private aiFacts: Map<string, AiEmployerFacts> = new Map()
  /** Canonical company name -> keys of its spellings that have AI data (see EmployerNameAlias). */
  private aliasGroups: Map<string, Set<string>> = new Map()
  /** Canonical company name -> key of the group's best record. */
  private aliasBest: Map<string, string> = new Map()
  /** Recently read full records (without prompts), least recently used first. */
  private records: Map<string, ScrapedEmployer> = new Map()

  constructor() {
    this.loadFromDatabase()
    // 2026-11-05: an employer graded by the rubric after the server started joins the in-memory index (without it search shows it unscored
    // until the next restart); in slices, so a big batch of new grades does not block the event loop.
    onRubricGradesAdded((keys) => this.addGradedEmployers(keys))
  }

  private addGradedEmployers(keys: string[]): void {
    let at = 0
    const slice = () => {
      for (const key of keys.slice(at, at + 200)) {
        try {
          const row = readScrapedEmployerCacheRow(key)
          const employer = row ? employerFromRow(row) : null
          if (employer && employerHasAnyAiData(employer)) this.remember(key, employer)
        } catch (error) {
          console.warn(`[ScrapedEmployerCache] Could not add the graded employer ${key}:`, error)
        }
      }
      at += 200
      if (at < keys.length) setImmediate(slice)
    }
    setImmediate(slice)
  }

  private normalizeEmployerName(name: string | undefined | null): string {
    return String(name ?? '').trim().toLowerCase()
  }

  private getEmployerKey(employer: ScrapedEmployer): string {
    return this.normalizeEmployerName(employer.name)
  }

  private refreshAliasGroup(canonical: string): void {
    const keys = this.aliasGroups.get(canonical)
    let bestKey: string | undefined
    let bestRank = Number.NEGATIVE_INFINITY
    for (const key of keys ?? []) {
      const facts = this.aiFacts.get(key)
      const rank = facts ? aliasRank(facts) : Number.NEGATIVE_INFINITY
      if (rank > bestRank) {
        bestRank = rank
        bestKey = key
      }
    }
    if (bestKey === undefined) {
      this.aliasGroups.delete(canonical)
      this.aliasBest.delete(canonical)
    } else {
      this.aliasBest.set(canonical, bestKey)
    }
  }

  /** Records what memory keeps about an employer (facts when it has AI data, the record in the LRU). */
  private remember(key: string, employer: ScrapedEmployer): void {
    const previous = this.aiFacts.get(key)
    if (employerHasAnyAiData(employer)) {
      const facts = factsFromEmployer(employer)
      this.aiFacts.set(key, facts)
      if (previous && previous.canonical !== facts.canonical) {
        this.aliasGroups.get(previous.canonical)?.delete(key)
        this.refreshAliasGroup(previous.canonical)
      }
      if (facts.canonical) {
        const group = this.aliasGroups.get(facts.canonical) ?? new Set<string>()
        group.add(key)
        this.aliasGroups.set(facts.canonical, group)
        this.refreshAliasGroup(facts.canonical)
      }
    } else if (previous) {
      this.forgetFacts(key)
    }
    const { aiPrompt: _prompt, ...record } = employer
    this.rememberRecord(key, record)
  }

  private forgetFacts(key: string): void {
    const previous = this.aiFacts.get(key)
    if (!previous) {
      return
    }
    this.aiFacts.delete(key)
    this.aliasGroups.get(previous.canonical)?.delete(key)
    this.refreshAliasGroup(previous.canonical)
  }

  private rememberRecord(key: string, employer: ScrapedEmployer): void {
    this.records.delete(key)
    this.records.set(key, employer)
    if (this.records.size > RECORD_CACHE_LIMIT) {
      const oldest = this.records.keys().next().value
      if (oldest !== undefined) {
        this.records.delete(oldest)
      }
    }
  }

  private toResult(employer: ScrapedEmployer): ScrapedEmployer {
    // Summaries as every page shows them: no one named, nothing personal about anyone (PeopleRedaction.ts; the owner,
    // 2026-10-06). The record keeps what the model wrote.
    return {
      ...employer,
      ai_summary: withoutPeople(employer.ai_summary, employer.name),
      ai_red_flag_summary: withoutPeople(employer.ai_red_flag_summary, employer.name),
      // 2026-10-16: an Impact summary that opens "It ..." gets its "X is an organisation that ..." line back (IdentityLead.ts).
      ai_impact_summary: withIdentityLead(withoutPeople(employer.ai_impact_summary, employer.name), employer.name,
        `${employer.ai_summary ?? ''} ${employer.employeeQualityOfLifeSummary ?? ''}`),
      employeeQualityOfLifeSummary: withoutPeople(employer.employeeQualityOfLifeSummary, employer.name),
      promptVersion: employer.promptVersion?.trim() || DEFAULT_COMPANY_PROMPT_VERSION,
    }
  }

  /** The full record (a copy) for a key, from the LRU or the database. */
  private load(key: string): ScrapedEmployer | null {
    let employer = this.records.get(key)
    if (employer) {
      this.rememberRecord(key, employer)
      return this.toResult(employer)
    }
    const row = readScrapedEmployerCacheRow(key)
    if (!row) {
      return null
    }
    employer = employerFromRow(row)
    this.rememberRecord(key, employer)
    return this.toResult(employer)
  }

  private placeholder(name: string): ScrapedEmployer {
    return {
      name,
      ai_summary: '',
      ai_red_flag_summary: '',
      ai_score: 0,
      ai_red_flag_score: 0,
      ai_impact_summary: '',
      ai_impact_score: 0,
      employeeQualityOfLifeScore: 0,
      employeeQualityOfLifeSummary: '',
      promptVersion: DEFAULT_COMPANY_PROMPT_VERSION,
    }
  }

  /** Key of the record with AI data a name resolves to (its own, or another spelling's), if any. */
  private aiKeyFor(name: string, key: string): string | undefined {
    if (this.aiFacts.has(key)) {
      return key
    }
    const aliasKey = isEmployerNameAliasingEnabled() ? this.aliasBest.get(canonicalEmployerName(name)) : undefined
    return aliasKey && aliasKey !== key ? aliasKey : undefined
  }

  /** The full record with AI data this name resolves to, without touching rows that have none. */
  private findAiRecord(name: string, key: string): ScrapedEmployer | null {
    const aiKey = this.aiKeyFor(name, key)
    return aiKey ? this.load(aiKey) : null
  }

  /**
   * The record for this exact name, or, when it has no AI data, the record of
   * another spelling of the same company that does.
   */
  getCachedEmployerByName(name: string): ScrapedEmployer | null {
    const key = this.normalizeEmployerName(name)
    if (!key) {
      return null
    }
    const withAiData = this.findAiRecord(name, key)
    if (withAiData) {
      return withAiData
    }
    // Rows without AI data hold nothing but the company name.
    const storedName = readScrapedEmployerCacheName(key)
    return storedName === null ? null : this.placeholder(storedName)
  }

  /**
   * Like getCachedEmployerByName, but only records with AI data (null otherwise), and no database read
   * for companies without any: for hot paths that treat "no record" and "no AI data" alike.
   */
  getEmployerWithAiDataByName(name: string): ScrapedEmployer | null {
    const key = this.normalizeEmployerName(name)
    return key ? this.findAiRecord(name, key) : null
  }

  /**
   * Score-only record (no summary texts, no database read) for a name with AI data, or null:
   * for ranking, which only needs the numbers. EmployerNameAlias.employerHasSummary still answers
   * whether each summary exists.
   */
  getEmployerScoresByName(name: string): ScrapedEmployer | null {
    const key = this.normalizeEmployerName(name)
    const aiKey = key ? this.aiKeyFor(name, key) : undefined
    const facts = aiKey ? this.aiFacts.get(aiKey) : undefined
    return facts ? scoresOnlyEmployer(facts) : null
  }

  getCachedEmployer(employer: ScrapedEmployer): ScrapedEmployer | null {
    return this.getCachedEmployerByName(employer.name)
  }

  /** The prompt that produced an employer's AI data ('' when none), read from the database. */
  getEmployerAiPrompt(name: string): string {
    const key = this.normalizeEmployerName(name)
    return key ? readScrapedEmployerAiPrompt(key) : ''
  }

  setCachedEmployer(employer: ScrapedEmployer, options: { quiet?: boolean } = {}): void {
    const key = this.getEmployerKey(employer)
    if (!key) {
      return
    }

    if (!options.quiet) console.log(
      `[ScrapedEmployerCache] setCachedEmployer key=${key} employer=${String(employer.name ?? '').trim()} ` +
      `ai_summary=${String(employer.ai_summary ?? '').slice(0, 120)} impact=${String(employer.ai_impact_summary ?? '').slice(0, 120)} qol=${String(employer.employeeQualityOfLifeSummary ?? '').slice(0, 120)}`,
    )

    this.remember(key, sanitizeBuiltInContamination({ ...employer }))
    this.saveToDatabase(employer)
    for (const listener of employerSavedListeners) {
      try {
        listener(employer)
      } catch (error) {
        console.warn('[ScrapedEmployerCache] Employer-saved listener failed:', error)
      }
    }
  }

  setCachedEmployers(employers: ScrapedEmployer[]): void {
    for (const employer of employers) {
      const key = this.getEmployerKey(employer)
      if (key) {
        this.remember(key, sanitizeBuiltInContamination({ ...employer }))
        this.saveToDatabase(employer)
      }
    }
  }

  hasEmployer(name: string): boolean {
    const key = this.normalizeEmployerName(name)
    return key ? this.aiFacts.has(key) || readScrapedEmployerCacheName(key) !== null : false
  }

  deleteCachedEmployerByName(name: string): void {
    const key = this.normalizeEmployerName(name)
    if (!key) {
      return
    }
    this.forgetFacts(key)
    this.records.delete(key)
    deleteScrapedEmployerCacheRow(key)
  }

  deleteCachedEmployer(employer: ScrapedEmployer): void {
    this.deleteCachedEmployerByName(employer.name)
  }

  /** Every stored employer, read from the database (without prompts). */
  getAllCachedEmployers(): ScrapedEmployer[] {
    return readAllScrapedEmployerCacheRows().map((row) => this.toResult(employerFromRow(row)))
  }

  get size(): number {
    return countScrapedEmployerCacheRows()
  }

  /** How many employers have AI data (the ones memory knows about). */
  get aiEmployerCount(): number {
    return this.aiFacts.size
  }

  clear(): void {
    for (const row of readAllScrapedEmployerCacheRows()) {
      deleteScrapedEmployerCacheRow(row.employerKey)
    }
    this.aiFacts.clear()
    this.aliasGroups.clear()
    this.aliasBest.clear()
    this.records.clear()
  }

  private loadFromDatabase(): void {
    try {
      if (countScrapedEmployerCacheRows() === 0) {
        this.importLegacyFileIfPresent()
      }
      for (const row of readScrapedEmployerAiFacts()) {
        let facts = factsFromRow(row)
        if (row.maybeBuiltInLeak) {
          const full = readScrapedEmployerCacheRow(row.employerKey)
          const employer = full ? employerFromRow(full) : null
          if (!employer || !employerHasAnyAiData(employer)) {
            continue
          }
          facts = factsFromEmployer(employer)
        }
        this.aiFacts.set(row.employerKey, facts)
        if (facts.canonical) {
          const group = this.aliasGroups.get(facts.canonical) ?? new Set<string>()
          group.add(row.employerKey)
          this.aliasGroups.set(facts.canonical, group)
        }
      }
      for (const canonical of this.aliasGroups.keys()) {
        this.refreshAliasGroup(canonical)
      }
      console.log(`[ScrapedEmployerCache] ${this.aiFacts.size} employers with AI data indexed; records load from SQLite on demand`)
    } catch (error) {
      console.warn('[ScrapedEmployerCache] Failed to load employer facts from SQLite:', error)
      this.aiFacts = new Map()
      this.aliasGroups = new Map()
      this.aliasBest = new Map()
    }
  }

  private saveToDatabase(employer: ScrapedEmployer): void {
    const sanitizedEmployer = sanitizeBuiltInContamination(employer)
    const key = this.getEmployerKey(sanitizedEmployer)
    if (!key) {
      return
    }

    upsertScrapedEmployerCacheRow({
      employerKey: key,
      name: sanitizedEmployer.name,
      aiSummary: sanitizedEmployer.ai_summary,
      aiRedFlagSummary: sanitizedEmployer.ai_red_flag_summary,
      aiScore: sanitizedEmployer.ai_score,
      aiRedFlagScore: sanitizedEmployer.ai_red_flag_score,
      aiImpactSummary: sanitizedEmployer.ai_impact_summary,
      aiImpactScore: sanitizedEmployer.ai_impact_score,
      employeeQolScore: sanitizedEmployer.employeeQualityOfLifeScore,
      employeeQolSummary: sanitizedEmployer.employeeQualityOfLifeSummary,
      locationFallback: sanitizedEmployer.location_fallback ?? '',
      promptVersion: sanitizedEmployer.promptVersion ?? DEFAULT_COMPANY_PROMPT_VERSION,
      // Records read back from the database carry no prompt: keep the stored one then.
      aiPrompt: employer.aiPrompt,
    })
  }

  private importLegacyFileIfPresent(): void {
    if (isSqlOnlyCacheLoadingEnabled()) {
      return
    }

    try {
      const parsed = cacheHandler.loadWithFallbackSync((raw) => {
        const value = JSON.parse(raw) as unknown
        if (!value || typeof value !== 'object' || Array.isArray(value)) {
          throw new Error('Cache payload is not a valid object')
        }
        return value as Record<string, CachedScrapedEmployer | ScrapedEmployer>
      })

      for (const [key, value] of Object.entries(parsed)) {
        const employer = value && typeof value === 'object' && 'employer' in value
          ? (value as CachedScrapedEmployer).employer
          : value as ScrapedEmployer
        const sanitizedEmployer = sanitizeBuiltInContamination(employer)
        upsertScrapedEmployerCacheRow({
          employerKey: key,
          name: sanitizedEmployer.name,
          aiSummary: sanitizedEmployer.ai_summary,
          aiRedFlagSummary: sanitizedEmployer.ai_red_flag_summary,
          aiScore: sanitizedEmployer.ai_score,
          aiRedFlagScore: sanitizedEmployer.ai_red_flag_score,
          aiImpactSummary: sanitizedEmployer.ai_impact_summary,
          aiImpactScore: sanitizedEmployer.ai_impact_score,
          employeeQolScore: sanitizedEmployer.employeeQualityOfLifeScore,
          employeeQolSummary: sanitizedEmployer.employeeQualityOfLifeSummary,
          locationFallback: sanitizedEmployer.location_fallback ?? '',
          promptVersion: sanitizedEmployer.promptVersion ?? DEFAULT_COMPANY_PROMPT_VERSION,
          aiPrompt: sanitizedEmployer.aiPrompt ?? '',
        })
      }

      console.log(`[ScrapedEmployerCache] Imported ${countScrapedEmployerCacheRows()} employers from legacy JSON into SQLite`)
    } catch (error) {
      console.warn(`[ScrapedEmployerCache] Failed to import legacy cache from ${CACHE_FILE}:`, error)
    }
  }
}
const scrapedEmployerCache = new ScrapedEmployerCache()

export function getOrCreateEmployer(job: ScrapedJob): ScrapedEmployer {
  if (job.scrapedEmployer) {
    job.scrapedEmployer.promptVersion = job.scrapedEmployer.promptVersion?.trim()
      || DEFAULT_COMPANY_PROMPT_VERSION
    return job.scrapedEmployer
  }

  const employerName = String(job.company_name ?? '').trim() || 'Unknown Employer'
  const cached = scrapedEmployerCache.getCachedEmployerByName(employerName)
  const employer: ScrapedEmployer = cached ?? {
    name: employerName,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_score: 0,
    ai_red_flag_score: 0,
    ai_impact_summary: '',
    ai_impact_score: 0,
    employeeQualityOfLifeScore: 0,
    employeeQualityOfLifeSummary: '',
    promptVersion: DEFAULT_COMPANY_PROMPT_VERSION,
  }

  job.scrapedEmployer = employer
  if (!cached) {
    scrapedEmployerCache.setCachedEmployer(employer)
  }
  return employer
}

export default scrapedEmployerCache
