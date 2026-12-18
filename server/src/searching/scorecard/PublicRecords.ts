import { BOT_INFO_URL, ROBOTS_PRODUCT_TOKEN } from '../../scraping/core/httpCache/ScraperIdentity.js'
import { cachedResearch } from './ResearchCache.js'
import { cleanName, norm, pyStr, strip } from './ResearchText.js'

// Public records for live prompt-8.0 research: the keyless sources of python/public_records.py (the one definition;
// this ports its sec(), propublica() and evidence_section(), and EmployerResearch.test.ts checks the port):
// - SEC EDGAR: public companies' filings. The SEC's fair-access policy wants a contact in the User-Agent and at most
//   10 requests a second.
// - ProPublica Nonprofit Explorer: IRS 990 figures. ProPublica's data terms: cite ProPublica, don't charge for the data
//   or republish it raw. The prompt's facts cite it.
// The batch notebook adds OSHA, Wage & Hour and CourtListener when their keys are set; none are yet.

export interface PublicRecordsConfig {
  sources: string[]
  years: number
  secBankruptcyAlarm: boolean
  title: string
  noRecords: string
  /** Lines with their page numbered on from the search results ([n] domain: text <url>), so answers can cite them. */
  numbered?: boolean
}

export interface PublicRecordsRecord {
  name: string
  company: string
  location: string
}

interface SecSubmissions {
  name?: string | null
  filings?: { recent?: Record<string, unknown[]> | null } | null
}

interface ProPublicaOrg {
  name?: string | null
  ein: number | string
  city?: string | null
  state?: string | null
}

interface ProPublicaFiling {
  tax_prd_yr?: number | string | null
  [field: string]: unknown
}

/** Where the records come from: the live APIs (cached), or a test's fixture. */
export interface RecordsSource {
  /** Public companies by norm(name) (the first listed wins): their CIK numbers. */
  secCompanies(): Promise<Map<string, number>>
  secSubmissions(cik: number): Promise<SecSubmissions | null>
  propublicaSearch(query: string): Promise<{ organizations?: ProPublicaOrg[] | null } | null>
  propublicaOrganization(ein: number | string): Promise<{ filings_with_data?: ProPublicaFiling[] | null } | null>
}

export interface SourceResult {
  status: string
  facts: string[]
  alarms: string[]
  /** The page the facts come from (the SEC's filings list, ProPublica's organisation page). */
  url?: string
}

export interface PublicRecordsResult {
  sources: Record<string, SourceResult>
  facts: string[]
  alarms: string[]
  /** Each line with its page (alarms first), for numbered evidence. */
  items: Array<{ text: string; url?: string }>
}

const STATE_NAMES: Record<string, string> = {
  alabama: 'AL', alaska: 'AK', arizona: 'AZ', arkansas: 'AR', california: 'CA', colorado: 'CO', connecticut: 'CT',
  delaware: 'DE', 'district of columbia': 'DC', florida: 'FL', georgia: 'GA', hawaii: 'HI', idaho: 'ID', illinois: 'IL',
  indiana: 'IN', iowa: 'IA', kansas: 'KS', kentucky: 'KY', louisiana: 'LA', maine: 'ME', maryland: 'MD',
  massachusetts: 'MA', michigan: 'MI', minnesota: 'MN', mississippi: 'MS', missouri: 'MO', montana: 'MT',
  nebraska: 'NE', nevada: 'NV', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
  'north carolina': 'NC', 'north dakota': 'ND', ohio: 'OH', oklahoma: 'OK', oregon: 'OR', pennsylvania: 'PA',
  'rhode island': 'RI', 'south carolina': 'SC', 'south dakota': 'SD', tennessee: 'TN', texas: 'TX', utah: 'UT',
  vermont: 'VT', virginia: 'VA', washington: 'WA', 'west virginia': 'WV', wisconsin: 'WI', wyoming: 'WY',
}
const STATE_CODES = new Set(Object.values(STATE_NAMES))

/** The employer's US state (two letters) from its location, when there's one; a two-letter code wins over a town named
 * for a state ("Oregon, OH" is in Ohio: public_records.employer_state). */
export function employerState(location: string): string {
  const parts = location.split(/[,;|]/).map((raw) => strip(raw))
  for (const part of parts) {
    if (/^[A-Z]{2}$/.test(part) && STATE_CODES.has(part)) return part
  }
  for (const part of parts) {
    if (STATE_NAMES[part.toLowerCase()]) return STATE_NAMES[part.toLowerCase()]
  }
  return ''
}

function employerName(record: PublicRecordsRecord): string {
  return record.company || record.name
}

function num(row: Record<string, unknown>, field: string): number {
  const value = row[field]
  if (value === null || value === undefined || value === '') return 0
  const parsed = Number(value)
  return Number.isFinite(parsed) ? parsed : 0
}

const DOLLARS = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })

function money(amount: number): string {
  return `$${DOLLARS.format(amount)}`
}

// Words a listed company's registered name can add to the employer's name and still be the same company
// (public_records.SEC_SAME_COMPANY_WORDS): "Kyndryl Holdings, Inc." for Kyndryl, "Amazon.com, Inc." for Amazon.
const SEC_SAME_COMPANY_WORDS = new Set(['INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'LLC', 'LTD', 'LIMITED', 'PLC', 'NV',
  'SA', 'AG', 'SE', 'THE', 'HOLDINGS', 'HOLDING', 'GROUP', 'COM'])

/** The employer's CIK: its exact name, else the only listed company whose name adds just a legal form or Holdings / Group. */
export function secCik(companies: Map<string, number>, employer: string): number | undefined {
  const exact = companies.get(employer)
  if (exact) return exact
  const longer = new Set([...companies].filter(([name]) => name.startsWith(`${employer} `)
    && name.slice(employer.length + 1).split(/\s+/).filter(Boolean).every((word) => SEC_SAME_COMPANY_WORDS.has(word))).map(([, cik]) => cik))
  return longer.size === 1 ? [...longer][0] : undefined
}

async function sec(record: PublicRecordsRecord, source: RecordsSource, config: PublicRecordsConfig, since: string): Promise<SourceResult> {
  const employer = norm(employerName(record))
  const cik = secCik(await source.secCompanies(), employer)
  if (!cik) return { status: 'ok', facts: [], alarms: [] }
  const data = await source.secSubmissions(cik)
  if (!data) throw new Error(`no SEC submissions for CIK ${cik}`)
  const recent = data.filings?.recent ?? {}
  const fields = Object.keys(recent)
  const count = fields.length ? Math.min(...fields.map((field) => (Array.isArray(recent[field]) ? recent[field].length : 0))) : 0
  const filings = Array.from({ length: count }, (_, i) => Object.fromEntries(fields.map((field) => [field, recent[field][i]])))
    .filter((row) => String(row.filingDate ?? '') >= since)
  const items = filings.filter((row) => row.form === '8-K').map((row) => [row.filingDate, String(row.items || '')] as const)
  const bankruptcy = items.filter(([, item]) => item.includes('1.03')).map(([date]) => pyStr(date))
  const restated = items.filter(([, item]) => item.includes('4.02')).map(([date]) => pyStr(date))
  const late = filings.filter((row) => String(row.form ?? '').startsWith('NT ')).map((row) => pyStr(row.filingDate))
  const facts = [`SEC: ${data.name !== undefined ? pyStr(data.name) : employer} (CIK ${cik}) filed ${filings.length} report(s) since ${since.slice(0, 4)}`
    + (late.length ? `; late-filing notices on ${late.slice(0, 3).join(', ')}` : '') + '.']
  if (restated.length) {
    facts.push(`SEC: earlier financial statements declared no longer reliable (8-K Item 4.02) on ${restated.slice(0, 3).join(', ')}.`)
  }
  const alarms = config.secBankruptcyAlarm && bankruptcy.length ? [`SEC: bankruptcy reported (8-K Item 1.03) on ${bankruptcy.slice(0, 3).join(', ')}`] : []
  return { status: 'ok', facts, alarms, url: `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${String(cik).padStart(10, '0')}` }
}

/** A short or one-word name matches unrelated organisations unless their state is the job's (public_records.needs_state). */
function needsState(employer: string): boolean {
  return employer.length < 8 || !employer.includes(' ')
}

// The match must be the employer (public_records.MIN_NONPROFIT_SPEND, 2026-10-04): a nonprofit with no filed figures, or
// earning and spending under $100,000 a year, isn't one (Circle K's match was a Nebraska club), nor is another state's
// organisation of a short or one-word name (Enterprise Center for Enterprise); checkPublicRecords skips ProPublica for a
// company the SEC lists (M&T Bank's match was a charitable trust).
const MIN_NONPROFIT_SPEND = 100_000

/** Words a nonprofit's registered name can add to the employer's name and still be the same organisation. */
const SAME_ENTITY_WORDS = new Set(['INC', 'INCORPORATED', 'CORP', 'CORPORATION', 'CO', 'COMPANY', 'LLC', 'LTD', 'LIMITED', 'THE', 'OF',
  'MEDICAL', 'CENTER', 'CENTRE', 'HOSPITAL', 'HOSPITALS', 'HEALTH', 'HEALTHCARE', 'SYSTEM', 'SYSTEMS', 'SERVICES', 'ASSOCIATION', 'SOCIETY'])

async function propublica(record: PublicRecordsRecord, source: RecordsSource): Promise<SourceResult> {
  const employer = norm(employerName(record))
  const state = employerState(record.location)
  // Searched nationwide: a job's place isn't where the charity is registered.
  const found = await source.propublicaSearch(cleanName(employerName(record)))
  const candidates = found?.organizations ?? []
  let orgs = candidates.filter((org) => norm(org.name ?? '') === employer)
  if (orgs.length === 0) {
    // A longer registered name, only when it's the only one and the extra words are a legal form or an institution's
    // (public_records.SAME_ENTITY_WORDS): "Kyndryl Charitable Foundation" is another organisation.
    const longer = candidates.filter((org) => {
      const name = norm(org.name ?? '')
      return name.startsWith(`${employer} `) && name.slice(employer.length + 1).split(/\s+/).filter(Boolean).every((word) => SAME_ENTITY_WORDS.has(word))
    })
    orgs = longer.length === 1 ? longer : []
  }
  if (orgs.length === 0) return { status: 'ok', facts: [], alarms: [] }
  const unclear: SourceResult = {
    status: 'ok', facts: orgs.length > 1 ? [`IRS 990 (via ProPublica): ${orgs.length} nonprofits share this name; none clearly this employer.`] : [], alarms: [],
  }
  const placed = needsState(employer) ? orgs.filter((one) => state && one.state === state) : orgs
  if (placed.length === 0) return unclear
  const org = placed.find((one) => state && one.state === state) ?? placed[0]
  if (placed.length > 1 && !(state && org.state === state)) return unclear
  const detail = await source.propublicaOrganization(org.ein)
  const latest = (detail?.filings_with_data ?? [])[0] as Record<string, unknown> | undefined
  if (!latest || Math.max(num(latest, 'totrevenue'), num(latest, 'totfuncexpns')) < MIN_NONPROFIT_SPEND) return unclear
  const figures = latest && Object.keys(latest).length > 0
    ? `; tax year ${pyStr(latest.tax_prd_yr)}: revenue ${money(num(latest, 'totrevenue'))}, expenses ${money(num(latest, 'totfuncexpns'))}, `
      + `assets ${money(num(latest, 'totassetsend'))}, liabilities ${money(num(latest, 'totliabend'))}`
    : ''
  return { status: 'ok', facts: [`IRS 990 (via ProPublica): ${pyStr(org.name)} (${org.city || ''}, ${org.state || ''}), EIN ${org.ein}${figures}.`], alarms: [],
    url: `https://projects.propublica.org/nonprofits/organizations/${org.ein}` }
}

/** Each source's facts and alarms for one employer (a source that fails is left out, as public_records.check does). */
export async function checkPublicRecords(record: PublicRecordsRecord, source: RecordsSource, config: PublicRecordsConfig, since: string): Promise<PublicRecordsResult> {
  const sources: Record<string, SourceResult> = {}
  for (const name of config.sources) {
    if (name === 'propublica' && (sources.sec?.facts.length ?? 0) > 0) {
      sources[name] = { status: 'ok: a company the SEC lists', facts: [], alarms: [] }
      continue
    }
    try {
      if (name === 'sec') sources[name] = await sec(record, source, config, since)
      else if (name === 'propublica') sources[name] = await propublica(record, source)
      else sources[name] = { status: 'skipped: not ported', facts: [], alarms: [] }
    } catch (error) {
      sources[name] = { status: `error: ${String(error).slice(0, 160)}`, facts: [], alarms: [] }
    }
  }
  const results = Object.values(sources)
  const items = [
    ...results.flatMap((result) => result.alarms.map((alarm) => ({ text: `ALERT: ${alarm}`, url: result.url }))),
    ...results.flatMap((result) => result.facts.map((fact) => ({ text: fact, url: result.url }))),
  ]
  return { sources, facts: results.flatMap((result) => result.facts), alarms: results.flatMap((result) => result.alarms), items }
}

/**
 * The public-records section of the evidence (alarms first). With config.numbered, a line with its page is a numbered
 * evidence item from firstNumber on ([n] domain: text <url>), as public_records.evidence_section does.
 */
export function publicRecordsSection(result: Pick<PublicRecordsResult, 'facts' | 'alarms'> & Partial<Pick<PublicRecordsResult, 'items'>>,
  config: PublicRecordsConfig, firstNumber = 1): string {
  const lines = [config.title]
  if (config.numbered) {
    let n = firstNumber
    for (const { text, url } of result.items ?? []) {
      lines.push(url ? `[${n++}] ${new URL(url).hostname.replace(/^www\./, '')}: ${text} <${url}>` : `- ${text}`)
    }
  } else {
    lines.push(...result.alarms.map((alarm) => `- ALERT: ${alarm}`), ...result.facts.map((fact) => `- ${fact}`))
  }
  if (lines.length === 1) lines.push(config.noRecords)
  return lines.join('\n')
}

/** The first day of the records' window: `years` years before today (365-day years, as Python counts). */
export function recordsSince(years: number, today = new Date()): string {
  const start = new Date(Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) - years * 365 * 86_400_000)
  return start.toISOString().slice(0, 10)
}

// ── The live APIs ────────────────────────────────────────────────────────────────────────────────
const RECORDS_MAX_AGE_MS = 30 * 24 * 60 * 60 * 1000
const SEC_COMPANIES_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000
const FETCH_TIMEOUT_MS = 45_000
// The site's public contact, which the SEC asks automated clients to give.
const CONTACT_EMAIL = String(process.env.SITE_CONTACT_EMAIL ?? '').trim() || 'contact.jobsearch.forgood@gmail.com'
const RECORDS_USER_AGENT = `${ROBOTS_PRODUCT_TOKEN}/1.0 (+${BOT_INFO_URL}; ${CONTACT_EMAIL})`
// At most one request per this many ms to each API (SEC: 10 a second allowed; ProPublica: be gentle).
const PACE_MS: Record<string, number> = { sec: 250, propublica: 1100 }
const nextAtMs: Record<string, number> = {}

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

async function pace(api: string): Promise<void> {
  const now = Date.now()
  const at = Math.max(now, nextAtMs[api] ?? 0)
  nextAtMs[api] = at + (PACE_MS[api] ?? 0)
  if (at > now) await sleep(at - now)
}

/** GET a JSON API (public_records._get): null on 404, retried on 429, 5xx and network errors. */
async function getJson(url: string, api: string): Promise<unknown> {
  for (let attempt = 0; attempt < 3; attempt++) {
    await pace(api)
    let response: Response
    try {
      response = await fetch(url, { headers: { 'User-Agent': RECORDS_USER_AGENT, Accept: 'application/json' }, signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) })
    } catch (error) {
      if (attempt === 2) throw error
      await sleep(3000 * (attempt + 1))
      continue
    }
    if (response.status === 429 || response.status >= 500) {
      if (attempt === 2) throw new Error(`${url} answered ${response.status}`)
      await sleep(15_000 * (attempt + 1))
      continue
    }
    if (response.status === 404) return null
    if (response.status >= 400) throw new Error(`${url} answered ${response.status}: ${(await response.text()).slice(0, 200)}`)
    try {
      return await response.json()
    } catch {
      return null
    }
  }
  return null
}

let secCompanies: { map: Map<string, number>; atMs: number } | null = null

/** SEC EDGAR and ProPublica, each answer cached (ResearchCache.ts). */
export const liveRecordsSource: RecordsSource = {
  async secCompanies() {
    if (secCompanies && Date.now() - secCompanies.atMs < SEC_COMPANIES_MAX_AGE_MS) return secCompanies.map
    const { value } = await cachedResearch(['sec-company-tickers'], SEC_COMPANIES_MAX_AGE_MS,
      async () => (await getJson('https://www.sec.gov/files/company_tickers.json', 'sec')) as Record<string, { cik_str: number; title: string }> | null)
    const map = new Map<string, number>()
    for (const row of Object.values(value ?? {})) {
      const key = norm(row.title)
      if (!map.has(key)) map.set(key, row.cik_str)
    }
    secCompanies = { map, atMs: Date.now() }
    return map
  },
  async secSubmissions(cik) {
    const { value } = await cachedResearch(['sec-submissions', cik], RECORDS_MAX_AGE_MS,
      async () => (await getJson(`https://data.sec.gov/submissions/CIK${String(cik).padStart(10, '0')}.json`, 'sec')) as SecSubmissions | null)
    return value
  },
  async propublicaSearch(query) {
    const { value } = await cachedResearch(['propublica-search', query], RECORDS_MAX_AGE_MS, async () =>
      (await getJson(`https://projects.propublica.org/nonprofits/api/v2/search.json?q=${encodeURIComponent(query)}`, 'propublica')) as
        { organizations?: ProPublicaOrg[] | null } | null)
    return value
  },
  async propublicaOrganization(ein) {
    const { value } = await cachedResearch(['propublica-org', ein], RECORDS_MAX_AGE_MS, async () =>
      (await getJson(`https://projects.propublica.org/nonprofits/api/v2/organizations/${encodeURIComponent(String(ein))}.json`, 'propublica')) as
        { filings_with_data?: ProPublicaFiling[] | null } | null)
    return value
  },
}
