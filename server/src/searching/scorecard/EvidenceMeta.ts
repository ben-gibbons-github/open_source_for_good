// What an evidence item is, for the scorecard's rules (scorecard v6): which kind of review page it is and how many reviews
// it covers, whether it's the employer describing itself or an official register's record, and a date for an undated
// item from its text. A port of python/evidence_meta.py (the one definition): EvidenceMeta.test.ts checks it against
// EvidenceMeta.parity.json, which `python3 python/evidence_meta.py --fixture` writes from the stored prompts.

import { siteBlocked } from './ResearchSites.js'

export type ReviewKind = 'main' | 'interviews' | 'single' | 'filtered' | 'role' | 'place' | 'other'

export interface ItemMeta {
  /** The item's date: stated, else the latest its text states (none after today); '' when neither. */
  date: string
  datedFromText: boolean
  /** The kind of review page, or null when it isn't on an employee review site. */
  reviewKind: ReviewKind | null
  /** How many reviews an aggregate review page says it covers. */
  reviews: number | null
  /** The employer's own description of itself: its site, careers pages, applicant-tracking pages and job ads. */
  own: boolean
  /** A public body's own site (a government, a public school or university, the NHS). */
  official: boolean
  /** An official register's record of the employer as a nonprofit or charity. */
  registry: boolean
  /** A press-release wire's item: the issuer's own words, for the mission rule (scorecard MISSION_SOURCES). */
  release: boolean
  /**
   * Its site is one research may not use (ResearchSites.ts, the user's rule of 2026-10-03): the scorecard counts a
   * citation of it as none, and the summaries' citations of it are dropped.
   */
  blocked: boolean
}

// ── Review pages ──────────────────────────────────────────────────────────────────────────────────
// Employee review sites (not customer reviews: Yelp, Trustpilot and Google ratings are customers' views of what it sells).
export const REVIEW_HOST = /(?:^|\.)(?:glassdoor|indeed|comparably|kununu|ambitionbox|careerbliss|repvue|teamblind|jobcase|breakroom|inhersight|fairygodboss|zippia|vault|payscale|seek|jobstreet|jobplanet|openwork|vorkers)\.[a-z.]+$/i
export const NARROW_KINDS: ReviewKind[] = ['single', 'filtered', 'role', 'place']
const GLASSDOOR_SINGLE = /-RVW\d+/i
const GLASSDOOR_KEYWORD = /_KH\d/i
const GLASSDOOR_TITLE = /_KO\d/i
const GLASSDOOR_PLACE = /_IL\.\d+,\d+_I[CMS]\d/i
const GLASSDOOR_PAGES = /^\/(?:Reviews|Interview|Overview)\//i
const INDEED_REVIEW = /^\/cmp\/[^/]+\/reviews\/[^/]+/i
const INDEED_COMPANY = /^\/cmp\/[^/]+(?:\/reviews)?\/?$/i
const SINGLE_TITLE = /\bEmployee Review\b|\bReview:\s/i

function parseUrl(url: string): { host: string; path: string; params: URLSearchParams } {
  try {
    const parsed = new URL(url)
    return { host: parsed.host.toLowerCase(), path: parsed.pathname, params: parsed.searchParams }
  } catch {
    return { host: '', path: '', params: new URLSearchParams() }
  }
}

/** Python's parse_qs leaves out keys with blank values. */
function hasParam(params: URLSearchParams, key: string): boolean {
  return params.getAll(key).some((value) => value !== '')
}

export function reviewKind(domain: string, url: string, title = ''): ReviewKind | null {
  const parsed = parseUrl(url)
  const host = (domain || parsed.host || '').toLowerCase().replace(/^www\./, '')
  if (!REVIEW_HOST.test(host)) return null
  const { path, params } = parsed
  if (host.includes('glassdoor.')) {
    if (!GLASSDOOR_PAGES.test(path)) return 'other'
    if (GLASSDOOR_SINGLE.test(path)) return 'single'
    if (GLASSDOOR_KEYWORD.test(path)) return 'filtered'
    if (GLASSDOOR_TITLE.test(path)) return 'role'
    if (GLASSDOOR_PLACE.test(path)) return 'place'
    return path.toLowerCase().startsWith('/interview/') ? 'interviews' : 'main'
  }
  if (host.includes('indeed.')) {
    if (INDEED_REVIEW.test(path) || (hasParam(params, 'id') && path.includes('/reviews'))) return 'single'
    if (!path.toLowerCase().startsWith('/cmp/')) return 'other'
    if (hasParam(params, 'ftopic') || hasParam(params, 'ftext')) return 'filtered'
    if (hasParam(params, 'fjobtitle')) return 'role'
    if (hasParam(params, 'floc')) return 'place'
    return INDEED_COMPANY.test(path) ? 'main' : 'other'
  }
  if (SINGLE_TITLE.test(title)) return 'single'
  return 'main'
}

const NUMBER = String.raw`(\d{1,3}(?:[,.]\d{3})+|\d+(?:\.\d+)?\s*[kK]|\d+)`
const REVIEW_COUNTS = [
  new RegExp(String.raw`\breviews?\s*\(\s*` + NUMBER + String.raw`\s*\)`, 'i'),
  new RegExp(String.raw`\(\s*` + NUMBER + String.raw`\s+(?:total\s+)?reviews?\s*\)`, 'i'),
  new RegExp(String.raw`\bbased on\s+` + NUMBER + String.raw`\s+(?:\w+\s+){0,2}?(?:reviews?|ratings?)\b`, 'i'),
  new RegExp(String.raw`\bout of\s+` + NUMBER + String.raw`\s+(?!stars?\b)(?:[A-Za-z&'.-]+\s+){0,6}?employee\s+reviews?\b`, 'i'),
  new RegExp(NUMBER + String.raw`\+?\s+(?:total\s+|employee\s+|company\s+|anonymous\s+)?reviews?\b`, 'i'),
]

function countNumber(text: string): number {
  const raw = text.trim().toLowerCase().replace(/ /g, '')
  if (raw.endsWith('k')) {
    const body = raw.slice(0, -1)
    const decimal = (body.split(',').length - 1) === 1 && !body.includes('.') ? body.replace(',', '.') : body.replace(/,/g, '')
    return Math.round(Number(decimal) * 1000)
  }
  return Number(raw.replace(/,/g, '').replace(/\./g, ''))
}

// AmbitionBox titles its page "Reviews by 700+ Employees": a floor for the page's count (9.2.6, python/evidence_meta.py). A
// smaller number found first is a sub-statistic's ("based on 52 reviews" for FORVIA HELLA's work-from-home figure), and with
// none found it is the count.
const REVIEWS_BY = new RegExp(String.raw`\breviews?\s+by\s+` + NUMBER + String.raw`\+?\s+employees\b`, 'i')

/** How many reviews a page's text says it covers (the first statement found, by the patterns' order; at least the "Reviews by N+ Employees" of its title), else null. */
export function reviewCount(text: string): number | null {
  const by = REVIEWS_BY.exec(text ?? '')
  const floor = by ? countNumber(by[1]) : 0
  for (const pattern of REVIEW_COUNTS) {
    const match = pattern.exec(text ?? '')
    if (match) {
      const count = countNumber(match[1])
      if (Number.isFinite(count) && count > 0 && count < 5_000_000) return Math.max(count, Number.isFinite(floor) ? floor : 0)
    }
  }
  return Number.isFinite(floor) && floor > 0 && floor < 5_000_000 ? floor : null
}

// ── The employer's own description of itself ─────────────────────────────────────────────────────
const ATS_HOST = /(?:^|\.)(?:myworkdayjobs\.com|greenhouse\.io|lever\.co|ashbyhq\.com|applicantpro\.com|icims\.com|jobvite\.com|smartrecruiters\.com|taleo\.net|successfactors\.(?:com|eu)|workable\.com|bamboohr\.com|recruitee\.com|teamtailor\.com|breezy\.hr|paylocity\.com|ultipro\.com|ukg\.net|workforcenow\.adp\.com|jazzhr\.com|applytojob\.com|firststage\.co|pinpointhq\.com|dayforcehcm\.com|oraclecloud\.com|avature\.net)$/i
const JOB_BOARD_HOST = /(?:^|\.)(?:talents\.vaia\.com|startup\.jobs|ziprecruiter\.com|himalayas\.app|jobleads\.com|jobgether\.com|reqhunt\.com|remotive\.com|migratemate\.co|snagajob\.com|simplyhired\.com|monster\.com|careerbuilder\.com|jooble\.org|talent\.com|lensa\.com|jobright\.ai|tealhq\.com|dice\.com|wellfound\.com|themuse\.com)$/i
const JOB_AD_PATH = /\/(?:jobs?|job-listing|careers?|vacanc(?:y|ies)|viewjob|job-detail|positions?|find-jobs)(?:\/|$|\?)|-jobs\.html/i
const ROLE_LINE = /^- (Company|Employer's website): (.+)$/gm

/** (company name, website domain) from a prompt's role details: what tells the employer's own pages apart. */
export function ownSite(prompt: string): { company: string; domain: string } {
  const lines = new Map<string, string>()
  for (const match of String(prompt ?? '').matchAll(ROLE_LINE)) lines.set(match[1], match[2])
  const domain = (lines.get("Employer's website") ?? '').trim().replace(/^(?:https?:\/\/)?(?:www\.)?/, '').split('/')[0].toLowerCase()
  return { company: (lines.get('Company') ?? '').trim(), domain }
}

export function selfDescription(domain: string, url: string, company: string, ownDomain: string): boolean {
  const host = (domain ?? '').toLowerCase().replace(/^www\./, '')
  const name = (company ?? '').toLowerCase().replace(/[^a-z0-9]/g, '')
  if (ownDomain && (host === ownDomain || host.endsWith(`.${ownDomain}`))) return true
  // Three letters count when they are a whole label (ohb.de for OHB: evidence_meta.self_description, 2026-10-05).
  if (name.length >= 3 && host.split('.').slice(0, -1).includes(name)) return true
  if (name.length >= 4 && host.replace(/[^a-z0-9]/g, '').includes(name) && /career|jobs|recruit|talent|^hr\./.test(host)) return true
  if (ATS_HOST.test(host) || JOB_BOARD_HOST.test(host)) return true
  return JOB_AD_PATH.test(parseUrl(url).path)
}

// Public bodies' own sites, intergovernmental ones included (evidence_meta.OFFICIAL_HOST, 2026-10-04).
const OFFICIAL_HOST = /(?:^|\.)(?:gov|mil|gouv|gob|govt|gc|go|gv|edu|ac|sch|k12\.[a-z]{2}\.us)(?:\.[a-z]{2})?$|(?:^|\.)(?:canada\.ca|europa\.eu|admin\.ch|bund\.de|nhs\.uk|nhs\.net|hscni\.net)$|\.int$|(?:^|\.)(?:un\.org|undp\.org|unicef\.org|unhcr\.org|wfp\.org|unesco\.org|ilo\.org|fao\.org|worldbank\.org|imf\.org|unfpa\.org|unops\.org|unwomen\.org|ifad\.org|unido\.org|unaids\.org|unep\.org|unhabitat\.org|unrwa\.org|unv\.org|ifc\.org|oecd\.org|wto\.org|iaea\.org|paho\.org)$/i

export function official(domain: string): boolean {
  return OFFICIAL_HOST.test((domain ?? '').toLowerCase().replace(/^www\./, ''))
}

// ── Official registers ────────────────────────────────────────────────────────────────────────────
const REGISTRY_HOST = /(?:^|\.)(?:projects\.propublica\.org|apps\.irs\.gov|irs\.gov|register-of-charities\.charitycommission\.gov\.uk|charitycommission\.gov\.uk)$/i
const NOT_A_MATCH = /share this name|none clearly this employer/i

export function registryRecord(domain: string, text: string): boolean {
  return REGISTRY_HOST.test((domain ?? '').toLowerCase().replace(/^www\./, '')) && !NOT_A_MATCH.test(text ?? '')
}

// ── Dates ─────────────────────────────────────────────────────────────────────────────────────────
const MONTHS: Record<string, number> = { jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12 }
const MONTH = String.raw`(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?`
const TEXT_DATES: Array<[RegExp, 'ymd' | 'mdy' | 'Mdy' | 'dMy']> = [
  [/\b((?:19|20)\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b/g, 'ymd'],
  [/\b(\d{1,2})\/(\d{1,2})\/((?:19|20)\d{2})\b/g, 'mdy'],
  [new RegExp(MONTH + String.raw`\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+((?:19|20)\d{2})\b`, 'gi'), 'Mdy'],
  [new RegExp(String.raw`\b(\d{1,2})(?:st|nd|rd|th)?\s+` + MONTH + String.raw`,?\s+((?:19|20)\d{2})\b`, 'gi'), 'dMy'],
  [/((?:19|20)\d{2})年(\d{1,2})月(\d{1,2})日/g, 'ymd'],
]

function isoDay(year: number, month: number, day: number): string | null {
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null
  return date.toISOString().slice(0, 10)
}

/** The latest date a text states (YYYY-MM-DD), none after today; '' when it states none. */
export function textDate(text: string, today: Date = new Date()): string {
  const limit = today.toISOString().slice(0, 10)
  let latest = ''
  for (const [pattern, order] of TEXT_DATES) {
    for (const match of String(text ?? '').matchAll(pattern)) {
      const [, a, b, c] = match
      let year: number, month: number, day: number
      if (order === 'ymd') [year, month, day] = [Number(a), Number(b), Number(c)]
      else if (order === 'mdy') [year, month, day] = Number(a) <= 12 ? [Number(c), Number(a), Number(b)] : [Number(c), Number(b), Number(a)]
      else if (order === 'Mdy') [year, month, day] = [Number(c), MONTHS[a.slice(0, 3).toLowerCase()], Number(b)]
      else [year, month, day] = [Number(c), MONTHS[b.slice(0, 3).toLowerCase()], Number(a)]
      const iso = isoDay(year, month, day)
      if (iso && iso <= limit && iso > latest) latest = iso
    }
  }
  return latest
}

// Press-release wires (evidence_meta.PRESS_WIRE, 2026-10-05): for the mission rule a release is its issuer announcing itself.
const PRESS_WIRE = /(?:^|\.)(?:prnewswire\.com|prnewswire\.co\.uk|businesswire\.com|globenewswire\.com|accesswire\.com|einpresswire\.com|newsfilecorp\.com|prweb\.com|newswire\.ca|newswire\.com|prlog\.org|openpr\.com|issuewire\.com|mynewsdesk\.com|news\.cision\.com|presseportal\.de|ots\.at|pressat\.co\.uk)$/i

export function pressRelease(domain: string): boolean {
  return PRESS_WIRE.test((domain ?? '').toLowerCase().replace(/^www\./, ''))
}

// ── An item's meta ────────────────────────────────────────────────────────────────────────────────
export function itemMeta(domain: string, date: string, text: string, url: string, company = '', ownDomain = '', today: Date = new Date()): ItemMeta {
  const title = (text ?? '').split(' — ')[0]
  const kind = reviewKind(domain, url, title)
  const inferred = date ? '' : textDate(text, today)
  return {
    date: date || inferred, datedFromText: Boolean(inferred), reviewKind: kind,
    reviews: kind === 'main' || kind === 'interviews' ? reviewCount(text) : null,
    own: selfDescription(domain, url, company, ownDomain), official: official(domain), registry: registryRecord(domain, text),
    release: pressRelease(domain), blocked: siteBlocked(url || domain),
  }
}
