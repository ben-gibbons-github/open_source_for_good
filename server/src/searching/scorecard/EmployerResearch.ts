import { NARROW_KINDS, reviewKind } from './EvidenceMeta.js'
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { researchRobotsRefusal } from '../../scraping/core/httpCache/RobotsPolicy.js'
import { researchSiteRulesOn, siteAllowed } from './ResearchSites.js'
import { SITE_USER_AGENT } from '../../scraping/core/httpCache/ScraperIdentity.js'
import { scorecardConfigDir } from './CompanyScorecard.js'
import { checkPublicRecords, liveRecordsSource, publicRecordsSection, recordsSince, type PublicRecordsConfig, type RecordsSource } from './PublicRecords.js'
import { cachedResearch } from './ResearchCache.js'
import { cleanName, collapseSpaces, employerDomain, fillTemplate, head, host, removeBracketed, researchName, rstrip, strip } from './ResearchText.js'

// Search-first evidence for a live prompt-8.0 question: what the batch notebook (server/notebooks/ai_batch.ipynb)
// gathers with python/search_first.Researcher for the task's searchFirst setup (profile 'review_rich', evidence
// 'scorecard'), done here so 8.0 runs live too. Four Parallel searches (what the employer is, reviews, risks, impact:
// one request each, with several phrasings and its own objective); results kept when they name the employer, once
// each, and only from sites whose robots.txt doesn't say ai-input=no or search=no (Content-Signal); then the keyless
// public records (PublicRecords.ts). The evidence must match Python's to the character, since the scorecard's points
// were fitted on it: the settings come from prompts/company_ai_v8/research.json (python/export_research.py), and
// EmployerResearch.test.ts checks this port against Python's evidence for cached searches.

export interface ResearchConfig {
  profile: string
  provider: string
  mode: string
  pricePerRequest: number
  queryTemplates: Record<string, string[]>
  objectives: Record<string, string>
  facetTitles: Record<string, string>
  maxResultsPerQuery: number
  maxChars: number
  /** AI crawlers whose robots.txt groups keep a page out of prompts (research_sites.AI_CRAWLERS). */
  aiCrawlers?: string[]
  noResults: string
  evidenceInstructions: string
  invalidJsonLine: string
  unidentifiedLine: string
  publicRecords: PublicRecordsConfig
  /** Each evidence section's search phrasings, by its title ({name} and the like in them): for the citations drawer. */
  sectionSearches?: Record<string, string[]>
  /** What tells the employer apart, added to every search's objective (search_first.employer_hint). */
  employerHint?: EmployerHintConfig
  /** Matters first within each facet (search_first.matters_first): a result about a matter already kept waits. */
  mattersFirst?: boolean
  /** Scorecard v6: single reviews and review pages filtered by a word, job title or place are left out (EvidenceMeta.ts). */
  dropNarrowReviews?: boolean
  matterStopwords?: string[]
  /** {legal_terms} for a job's country (search_first.LEGAL_TERMS, COUNTRY_ALIASES). */
  legalTerms?: Record<string, string>
  countryAliases?: Record<string, string>
  /** Words a one-word name may run on into and still be the employer (search_first.NAME_SUFFIXES). */
  nameSuffixes?: string[]
  /** search_first.GENERIC_NAME_WORDS: a name whose Company/Group/Co leaves one of these is searched with it. */
  genericNameWords?: string[]
  /** Government pages keep a longer excerpt (search_first.GOVERNMENT_MAX_CHARS, GOVERNMENT_HOST). */
  governmentMaxChars?: number
  /** Employee review pages (and candidates' interview pages) keep a longer excerpt (the profile's review_max_chars). */
  reviewMaxChars?: number
  governmentHost?: string
  /** Pages a chatbot wrote are left out (search_first.AI_WRITTEN_URL, AI_WRITTEN_TEXT; case-insensitive). */
  aiWritten?: { url: string; text: string }
  /** A result with no date takes the latest date its text states, none after today (search_first.TEXT_DATES). */
  textDates?: Array<{ pattern: string; order: 'ymd' | 'mdy' | 'Mdy' | 'dMy'; ignoreCase: boolean }>
}

export interface EmployerHintConfig {
  intro: string
  website: string
  title: string
  about: string
  join: string
  outro: string
  aboutChars: number
  /** The prompt's job-title line (prompt 8.0's employer lines): '- A job it is hiring for: "{title}"'. */
  titleLine: string
  aboutLinePrefix: string
}

let researchConfig: ResearchConfig | null = null

export function loadResearchConfig(): ResearchConfig {
  researchConfig ??= JSON.parse(readFileSync(path.join(scorecardConfigDir(), 'research.json'), 'utf8')) as ResearchConfig
  return researchConfig
}

/** Who the question is about, from the prompt's role details (search_first.Researcher.record_for). */
export interface ResearchRecord {
  name: string
  company: string
  location: string
  context: string
}

const ROLE_DETAILS = /## Role Details\n- Company: ([^\n]*)\n- Location: ([^\n]*)\n- Job posting URL: ([^\n]*) \(source: ([^)\n]*)\)\n((?:- [^\n]*\n)*)/

export function recordFor(prompt: string, employerName: string): ResearchRecord {
  const role = ROLE_DETAILS.exec(`${rstrip(prompt)}\n`)
  return role
    ? { name: employerName, company: strip(role[1]), location: strip(role[2]), context: strip(role[5]) }
    : { name: employerName, company: employerName, location: '', context: '' }
}

let genericWords: { from: string[] | undefined; words: ReadonlySet<string> } | null = null

function searchName(record: ResearchRecord): string {
  const from = loadResearchConfig().genericNameWords
  if (!genericWords || genericWords.from !== from) genericWords = { from, words: new Set(from ?? []) }
  return researchName(record.company || record.name, genericWords.words)
}

/** Each facet's queries (search_first.build_queries): a phrasing needing a value the record lacks is left out. */
/** The country a job's location names (search_first.country_of): its parts, last first, by LEGAL_TERMS' names or aliases. */
export function countryOf(location: string, config: Pick<ResearchConfig, 'legalTerms' | 'countryAliases'> = loadResearchConfig()): string {
  const known = new Map(Object.keys(config.legalTerms ?? {}).map((name) => [name.toLowerCase(), name]))
  const parts = String(location ?? '').split(/[,;|()]/).map((part) => strip(part).toLowerCase()).filter(Boolean)
  for (const part of parts.reverse()) {
    if (known.has(part)) return known.get(part)!
    if (config.countryAliases?.[part]) return config.countryAliases[part]
  }
  return ''
}

export function buildQueries(record: ResearchRecord, templates: Record<string, string[]>, config: Pick<ResearchConfig, 'legalTerms' | 'countryAliases'> = loadResearchConfig()): Array<{ facet: string; queries: string[] }> {
  // The first place listed, without notes in brackets, city and region only.
  const place = removeBracketed(record.location.split(/[;|]/)[0])
  const location = place.split(',').slice(0, 2).map(strip).filter(Boolean).join(', ')
  const values: Record<string, string> = {
    name: searchName(record),
    location: ['', 'unknown', 'remote'].includes(location.toLowerCase()) ? '' : location,
    domain: employerDomain(record.context),
    legal_terms: config.legalTerms?.[countryOf(record.location, config)] ?? '',
  }
  const out: Array<{ facet: string; queries: string[] }> = []
  for (const [facet, phrasings] of Object.entries(templates)) {
    const queries = phrasings
      .filter((one) => [...one.matchAll(/\{(\w+)\}/g)].every(([, field]) => values[field]))
      .map((one) => strip(collapseSpaces(fillTemplate(one, values))))
    if (queries.length > 0) out.push({ facet, queries })
  }
  return out
}

export function facetObjective(record: ResearchRecord, facet: string, config: ResearchConfig): string {
  const objective = fillTemplate(config.objectives[facet], { name: searchName(record), location: record.location })
  return objective + (config.employerHint ? employerHint(record, config.employerHint) : '')
}

/** The quoted value of the employer line starting with `prefix` ('' when there's none). */
function contextLine(context: string, prefix: string): string {
  for (const raw of context.split('\n')) {
    const line = strip(raw)
    if (line.startsWith(prefix) && line.endsWith('"')) return line.slice(prefix.length, -1)
  }
  return ''
}

/** search_first.cut_words: at most `limit` characters, cut at a word and closed with an ellipsis when longer. */
export function cutWords(text: string, limit: number): string {
  const clean = strip(collapseSpaces(text))
  const chars = Array.from(clean)
  if (chars.length <= limit) return clean
  const kept = chars.slice(0, limit - 1)
  const space = kept.lastIndexOf(' ')
  return (space > Math.floor(limit / 2) ? kept.slice(0, space) : kept).join('').replace(/[ ,;:.\-–—]+$/, '') + '…'
}

/** ' The employer meant: …' (search_first.employer_hint): its website, a job it's hiring for, how its ad describes it. */
export function employerHint(record: ResearchRecord, hint: EmployerHintConfig): string {
  const domain = employerDomain(record.context)
  const title = contextLine(record.context, hint.titleLine.split('{title}')[0])
  const about = contextLine(record.context, hint.aboutLinePrefix)
  const parts = [
    ...(domain ? [fillTemplate(hint.website, { domain })] : []),
    ...(title ? [fillTemplate(hint.title, { title })] : []),
    ...(about ? [fillTemplate(hint.about, { about: cutWords(about, hint.aboutChars) })] : []),
  ]
  return parts.length > 0 ? ` ${hint.intro}${parts.join(hint.join)}${hint.outro}` : ''
}

/** The job-title line prompt 8.0's employer lines carry (search_first.with_job_title), or '' without a title. */
export function jobTitleLine(title: unknown, config = loadResearchConfig()): string {
  const clean = strip(collapseSpaces(String(title ?? ''))).replace(/"/g, "'")
  return clean && config.employerHint ? fillTemplate(config.employerHint.titleLine, { title: clean }) : ''
}

export interface SearchResult {
  url: string
  title: string
  date: string
  text: string
}

/** Whether a result is about this employer: its name (or the name without spaces), or its own domain, appears in it. */
/** search_first.fold: lower case, without accents, apostrophes replaced ("Intermarché" = "intermarche"). */
export function fold(text: string, apostrophe = ''): string {
  return String(text ?? '').toLowerCase().normalize('NFKD').replace(/\p{Mn}/gu, '').replace(/['\u2019]/g, apostrophe)
}

const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/**
 * Whether a result is about this employer (search_first.relevant): its cleaned name as whole words ("Accent" isn't
 * AccentCare), allowing a corporate suffix run on to a one-word name; a name of more than one part also without its
 * spaces or punctuation, as in a URL or handle; or its own domain.
 */
export function relevant(result: SearchResult, name: string, domain: string, suffixes = loadResearchConfig().nameSuffixes ?? []): boolean {
  const raw = [result.title ?? '', result.text ?? '', result.url ?? ''].join(' ')
  const haystack = fold(raw)
  const phrase = strip(collapseSpaces(fold(name)))
  const compact = phrase.replace(/[^a-z0-9]/g, '')
  if (phrase) {
    const suffix = compact === phrase && suffixes.length > 0 ? `(?:${suffixes.map(escapeRegExp).join('|')})?` : ''
    const pattern = new RegExp(`(?<![a-z0-9])${escapeRegExp(phrase)}${suffix}(?![a-z0-9])`)
    // Apostrophes dropped ("Lowes" for Lowe's) or spaced ("SpaceX's" for SpaceX).
    if ([haystack, fold(raw, ' ')].some((text) => pattern.test(collapseSpaces(text)))) return true
  }
  if (compact !== phrase && compact.length >= 5 && haystack.replace(/[^a-z0-9]/g, '').includes(compact)) return true
  return Boolean(domain && haystack.includes(domain))
}

// ── Matters first (search_first.matters_first) ─────────────────────────────────────────────────────
const MATTER_WORD = /[a-zà-ÿ]{4,}/g
const MONEY = /\$\s?(\d[\d,.]*)\s*(k|thousand|m|million|bn|b|billion)?\b/gi

interface MatterSignature { words: Set<string>; amounts: number[]; date: string }

function matterSignature(result: SearchResult, nameWords: Set<string>, stopwords: Set<string>): MatterSignature {
  const text = `${result.title ?? ''} ${head(String(result.text ?? ''), 400)}`.toLowerCase()
  const words = new Set((text.match(MATTER_WORD) ?? []).filter((word) => !stopwords.has(word) && !nameWords.has(word)))
  const amounts: number[] = []
  for (const match of text.matchAll(MONEY)) {
    let value = Number(match[1].replace(/,/g, '').replace(/\.+$/, ''))
    if (!Number.isFinite(value) || !/^\d+(\.\d+)?$/.test(match[1].replace(/,/g, '').replace(/\.+$/, ''))) continue
    const unit = (match[2] ?? '').toLowerCase()
    value *= unit === 'k' || unit === 'thousand' ? 1e3 : unit === 'm' || unit === 'million' ? 1e6 : unit === 'b' || unit === 'bn' || unit === 'billion' ? 1e9 : 1
    if (value >= 1000 && !amounts.includes(value)) amounts.push(value)
  }
  return { words, amounts, date: head(String(result.date ?? ''), 10) }
}

/** date.fromisoformat for "YYYY-MM-DD" and "YYYYMMDD": a real calendar date, or null. */
function isoDay(text: string): number | null {
  const match = /^(\d{4})-?(\d{2})-?(\d{2})$/.exec(text)
  if (!match || (text.length !== 10 && text.length !== 8) || (text.length === 10 && !text.includes('-'))) return null
  const [year, month, day] = [Number(match[1]), Number(match[2]), Number(match[3])]
  const time = Date.UTC(year, month - 1, day)
  const back = new Date(time)
  return back.getUTCFullYear() === year && back.getUTCMonth() === month - 1 && back.getUTCDate() === day ? time / 86_400_000 : null
}

function sameMatter(a: MatterSignature, b: MatterSignature): boolean {
  let shared = 0
  for (const word of a.words) if (b.words.has(word)) shared += 1
  const overlap = shared / Math.max(1, a.words.size + b.words.size - shared)
  const [dayA, dayB] = [a.date ? isoDay(a.date) : null, b.date ? isoDay(b.date) : null]
  const days = dayA !== null && dayB !== null ? Math.abs(dayA - dayB) : null
  if (overlap >= 0.35) return true
  if (days !== null && days <= 10 && overlap >= 0.2) return true
  return days !== null && days <= 30 && a.amounts.some((x) => b.amounts.some((y) => Math.abs(x - y) <= 0.1 * Math.max(x, y)))
}

/** Results reordered so each matter's first result comes before any second result about it. */
export function mattersFirst(results: SearchResult[], name: string, stopwords: readonly string[]): SearchResult[] {
  const nameWords = new Set(name.toLowerCase().match(MATTER_WORD) ?? [])
  const stop = new Set(stopwords)
  const signatures = results.map((result) => matterSignature(result, nameWords, stop))
  const first: number[] = []
  const rest: number[] = []
  signatures.forEach((signature, i) => (first.some((j) => sameMatter(signature, signatures[j])) ? rest : first).push(i))
  return [...first, ...rest].map((i) => results[i])
}

export interface ResearchDeps {
  search(queries: string[], objective: string): Promise<{ results: SearchResult[]; cost: number; cached: boolean }>
  /**
   * Whether the page may go into a prompt: its robots.txt lets our crawler and every AI crawler it names fetch it, its
   * Content-Signal doesn't say ai-input=no or search=no, and its site is allowed (ResearchSites.ts).
   */
  allowed(url: string): Promise<boolean>
}

export interface ResearchStats {
  requests: number
  results: number
  irrelevant: number
  optedOut: number
  duplicates: number
  kept: number
  /** Results left out because a chatbot wrote them. */
  aiWritten?: number
  /** Narrow review pages left out (scorecard v6). */
  narrowReviews?: number
  /** What the searches not already cached cost (USD). */
  searchCost: number
}

async function mapLimit<T, R>(items: readonly T[], limit: number, work: (item: T) => Promise<R>): Promise<R[]> {
  const out = new Array<R>(items.length)
  let next = 0
  const lane = async () => {
    while (next < items.length) {
      const index = next++
      out[index] = await work(items[index])
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, lane))
  return out
}

/** Whether a site is a government's (search_first.is_government): its pages keep a longer excerpt. */
export function isGovernment(hostName: string, config: Pick<ResearchConfig, 'governmentHost'> = loadResearchConfig()): boolean {
  return Boolean(config.governmentHost) && new RegExp(config.governmentHost!).test(hostName.toLowerCase())
}

/** Whether a chatbot wrote the page (search_first.is_ai_written): left out of the evidence. */
export function isAiWritten(result: SearchResult, config: Pick<ResearchConfig, 'aiWritten'> = loadResearchConfig()): boolean {
  if (!config.aiWritten) return false
  return new RegExp(config.aiWritten.url, 'i').test(String(result.url ?? '')) || new RegExp(config.aiWritten.text, 'i').test(String(result.text ?? ''))
}

/** A single review or a review page filtered by a word, job title or place (search_first's drop_narrow_reviews). */
function isNarrowReview(result: SearchResult, url: string, config: Pick<ResearchConfig, 'dropNarrowReviews'>): boolean {
  if (!config.dropNarrowReviews) return false
  const kind = reviewKind('', url, String(result.title ?? ''))
  return kind !== null && NARROW_KINDS.includes(kind)
}

const MONTH_NUMBERS: Record<string, number> = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 }
const twoDigits = (n: number) => String(n).padStart(2, '0')

/** "YYYY-MM-DD" in local time (Python's date.today()). */
export function localIsoDay(date: Date): string {
  return `${date.getFullYear()}-${twoDigits(date.getMonth() + 1)}-${twoDigits(date.getDate())}`
}

/** The latest date a text states (search_first.text_date), none after `today` ("YYYY-MM-DD"); '' when it states none. */
export function textDate(text: string, today: string, config: Pick<ResearchConfig, 'textDates'> = loadResearchConfig()): string {
  let latest = ''
  for (const { pattern, order, ignoreCase } of config.textDates ?? []) {
    for (const match of String(text ?? '').matchAll(new RegExp(pattern, ignoreCase ? 'gi' : 'g'))) {
      const [a, b, c] = [match[1], match[2], match[3]]
      let [year, month, day] = [0, 0, 0]
      if (order === 'ymd') [year, month, day] = [Number(a), Number(b), Number(c)]
      else if (order === 'mdy') [year, month, day] = Number(a) <= 12 ? [Number(c), Number(a), Number(b)] : [Number(c), Number(b), Number(a)]
      else if (order === 'Mdy') [year, month, day] = [Number(c), MONTH_NUMBERS[a.slice(0, 3).toLowerCase()], Number(b)]
      else [year, month, day] = [Number(c), MONTH_NUMBERS[b.slice(0, 3).toLowerCase()], Number(a)]
      // A real calendar date only (date(2020, 2, 31) raises in Python).
      if (!(month >= 1 && month <= 12 && day >= 1 && day <= new Date(Date.UTC(year, month, 0)).getUTCDate())) continue
      const iso = `${year}-${twoDigits(month)}-${twoDigits(day)}`
      if (iso <= today && iso > latest) latest = iso
    }
  }
  return latest
}

/** Search, filter and number the evidence for one employer (search_first.gather). */
export async function gatherEvidence(record: ResearchRecord, deps: ResearchDeps, config = loadResearchConfig(), today = localIsoDay(new Date())): Promise<{ evidence: string; stats: ResearchStats }> {
  const name = searchName(record)
  const domain = employerDomain(record.context)
  const batches = await Promise.all(buildQueries(record, config.queryTemplates, config).map(async ({ facet, queries }) =>
    ({ facet, ...(await deps.search(queries, facetObjective(record, facet, config))) })))
  // The sites of every result that could be kept, looked up together (robots.txt is cached for a day).
  const candidates = new Set<string>()
  for (const batch of batches) {
    for (const result of batch.results) {
      const url = String(result.url ?? '').split('#')[0]
      if (url && relevant(result, name, domain, config.nameSuffixes ?? []) && !isAiWritten(result, config) && !isNarrowReview(result, url, config)) candidates.add(url)
    }
  }
  const allowed = new Map(await mapLimit([...candidates], 8, async (url) => [url, await deps.allowed(url)] as const))

  const stats: ResearchStats = {
    requests: batches.length, results: 0, irrelevant: 0, optedOut: 0, duplicates: 0, kept: 0,
    searchCost: batches.reduce((sum, batch) => sum + (batch.cached ? 0 : batch.cost), 0),
  }
  const seen = new Set<string>()
  const lines: string[] = []
  let number = 0
  for (const batch of batches) {
    let kept: SearchResult[] = []
    for (const result of batch.results) {
      stats.results += 1
      const url = String(result.url ?? '').split('#')[0]
      if (!url || seen.has(url) || kept.some((k) => String(k.url ?? '').split('#')[0] === url)) {
        stats.duplicates += 1
        continue
      }
      if (!relevant(result, name, domain, config.nameSuffixes ?? [])) {
        stats.irrelevant += 1
        continue
      }
      if (isAiWritten(result, config)) {
        stats.aiWritten = (stats.aiWritten ?? 0) + 1
        continue
      }
      if (isNarrowReview(result, url, config)) {
        stats.narrowReviews = (stats.narrowReviews ?? 0) + 1
        continue
      }
      if (allowed.get(url) === false) {
        stats.optedOut += 1
        continue
      }
      kept.push(result)
      if (kept.length >= config.maxResultsPerQuery && !config.mattersFirst) break
    }
    if (config.mattersFirst) kept = mattersFirst(kept, name, config.matterStopwords ?? []).slice(0, config.maxResultsPerQuery)
    for (const result of kept) seen.add(String(result.url ?? '').split('#')[0])
    stats.kept += kept.length
    lines.push(`### ${config.facetTitles[batch.facet] ?? batch.facet}`)
    if (kept.length === 0) lines.push(config.noResults)
    for (const result of kept) {
      number += 1
      let limit = isGovernment(host(result.url), config) ? Math.max(config.maxChars, config.governmentMaxChars ?? 0) : config.maxChars
      if (config.reviewMaxChars && ['main', 'interviews'].includes(String(reviewKind(host(result.url), String(result.url ?? ''), String(result.title ?? ''))))) {
        limit = Math.max(limit, config.reviewMaxChars)
      }
      const text = head(strip(collapseSpaces(String(result.text || result.title || ''))), limit)
      const dated = result.date ? head(result.date, 10) : textDate(text, today, config)
      const date = dated ? `, ${dated}` : ''
      // The page's address closes the line, so an answer's [n] can link to it.
      lines.push(`[${number}] ${host(result.url)}${date}: ${head(strip(String(result.title ?? '')), 120)} — ${text} <${head(result.url, 300)}>`)
    }
  }
  return { evidence: lines.join('\n'), stats }
}

/** The prompt with its evidence after it, and the "identified" rule in place of "return invalid json" (search_first.finish_prompt). */
export function finishPrompt(prompt: string, evidence: string, config = loadResearchConfig()): string {
  let out = rstrip(prompt)
  // No retry would find more: the evidence is fixed, so an employer that can't be identified says so.
  out = out.includes(config.invalidJsonLine) ? out.split(config.invalidJsonLine).join(config.unidentifiedLine) : `${out}\n${config.unidentifiedLine}`
  return `${out}\n\n${config.evidenceInstructions}\n${evidence}\n`
}

// ── Live searches ────────────────────────────────────────────────────────────────────────────────
// A search is asked again after this long (a re-roll within it reuses the results; only the model is asked again).
const SEARCH_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000
const SEARCH_TIMEOUT_MS = 60_000
const PARALLEL_SEARCH_URL = 'https://api.parallel.ai/v1/search'

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

interface ParallelResult {
  url?: string | null
  title?: string | null
  publish_date?: string | null
  excerpts?: string[] | null
}

/** One Parallel search request (search_first._parallel): up to 10 results, each with excerpts picked for the objective. */
async function parallelSearch(queries: string[], objective: string, mode: string): Promise<SearchResult[]> {
  const apiKey = String(process.env.PARALLEL_API_KEY ?? '').trim()
  if (!apiKey) {
    throw new Error('PARALLEL_API_KEY is not set in server/.env: live prompt 8.0 searches the web through Parallel')
  }
  for (let attempt = 0; ; attempt++) {
    let response: Response
    try {
      response = await fetch(PARALLEL_SEARCH_URL, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'x-api-key': apiKey, 'User-Agent': SITE_USER_AGENT },
        body: JSON.stringify({ objective, search_queries: queries, mode }),
        signal: AbortSignal.timeout(SEARCH_TIMEOUT_MS),
      })
    } catch (error) {
      if (attempt >= 2) throw error
      await sleep(3000 * (attempt + 1))
      continue
    }
    if ([429, 500, 502, 503, 504].includes(response.status) && attempt < 2) {
      await sleep(response.status === 429 ? 10_000 : 3000 * (attempt + 1))
      continue
    }
    if (response.status >= 400) {
      throw new Error(`Parallel search answered ${response.status}: ${(await response.text()).slice(0, 300)}`)
    }
    const data = (await response.json()) as { results?: ParallelResult[] | null }
    return (data.results ?? []).map((result) => ({
      url: String(result.url ?? ''),
      title: String(result.title || ''),
      date: String(result.publish_date || ''),
      text: (result.excerpts ?? []).join(' … '),
    }))
  }
}

function liveDeps(config: ResearchConfig): ResearchDeps {
  return {
    async search(queries, objective) {
      const { value, cached } = await cachedResearch(['search', config.provider, queries, objective, config.maxChars], SEARCH_MAX_AGE_MS,
        () => parallelSearch(queries, objective, config.mode))
      return { results: value, cost: config.pricePerRequest, cached }
    },
    async allowed(url) {
      // Always: a robots.txt Content-Signal saying ai-input=no or search=no keeps the page out. With the site rules on
      // (ResearchSites.ts, off by default): only allowed sites, and never a page its robots.txt keeps us or a named AI
      // crawler from, whoever fetched it. An address that can't be read is left out.
      const rules = researchSiteRulesOn()
      if (!siteAllowed(url)) return false
      try {
        return (await researchRobotsRefusal(new URL(url), config.aiCrawlers ?? [], rules)) === null
      } catch {
        return !rules
      }
    },
  }
}

export interface ResearchedPrompt {
  prompt: string
  stats: ResearchStats & { publicFacts: number; publicAlarms: number }
}

/**
 * A prompt-8.0 question with its research added, as the batch notebook sends it: public records, then the search
 * evidence, then the finished prompt. Throws when the searches fail (nothing is asked of the model then).
 */
export async function researchCompanyAiPrompt(
  prompt: string,
  employerName: string,
  options: { deps?: ResearchDeps; records?: RecordsSource; today?: Date } = {},
): Promise<ResearchedPrompt> {
  const config = loadResearchConfig()
  // Tests pass their own searches and records: a test never pays for a search.
  if (process.env.VITEST && (!options.deps || !options.records)) {
    throw new Error('live employer research is off in tests')
  }
  const record = recordFor(prompt, employerName)
  const [gathered, records] = await Promise.all([
    gatherEvidence(record, options.deps ?? liveDeps(config), config, localIsoDay(options.today ?? new Date())),
    checkPublicRecords(record, options.records ?? liveRecordsSource, config.publicRecords, recordsSince(config.publicRecords.years, options.today)),
  ])
  // Numbered public records follow the search results' numbers (public_records.evidence_section).
  const firstNumber = Math.max(0, ...[...gathered.evidence.matchAll(/^\[(\d+)\]/gm)].map((match) => Number(match[1]))) + 1
  const evidence = `${publicRecordsSection(records, config.publicRecords, firstNumber)}\n${gathered.evidence}`
  return {
    prompt: finishPrompt(prompt, evidence, config),
    stats: { ...gathered.stats, publicFacts: records.facts.length, publicAlarms: records.alarms.length },
  }
}
