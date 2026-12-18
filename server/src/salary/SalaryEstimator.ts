import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { gunzipSync } from 'node:zlib'
import { foldAccents } from '../searchIndex/searchText.js'

// Per-job salary estimates from public wage data, with no model and no AI call per job: a port of
// python/salary_estimate.py (the one definition; its accuracy is in python/experiments/2026-09-30_salary_estimates.ipynb).
//   1. The title -> an occupation (SOC code): O*NET's job titles, exact after normalising, else the most similar by
//      character 3-5-grams (TF-IDF cosine, as scikit-learn's TfidfVectorizer(analyzer='char_wb') computes it).
//   2. The occupation in the job's state -> BLS OEWS wage percentiles (national when the state has none).
//   3. The job's seniority picks the percentile; "manager" postings use the management 25th percentile.
// The data comes from data/salary/salary_data.json (python/export_salary_data.py).
// Outside the US (estimates v2, python/world_wages.py): the occupation's ISCO-08 major group, the country's mean earnings
// for it (ILOSTAT; else its skill level's, else all employees'), times the occupation's US pay within that set, times the
// country's level from its own job ads; a title O*NET doesn't match is matched against ESCO's labels in every EU language.

export const SALARY_DATA_CREDITS = 'Estimated from U.S. Bureau of Labor Statistics wage data (OEWS, May 2025) and O*NET 31.0 job titles '
  + '(U.S. Department of Labor, Employment and Training Administration; CC BY 4.0).'
export const WORLD_SALARY_CREDITS = 'Estimated from International Labour Organization earnings by occupation group (ILOSTAT; CC BY 4.0), '
  + "each occupation's pay within its group from U.S. Bureau of Labor Statistics data, ESCO occupation titles (European Commission) "
  + 'and O*NET 31.0 job titles (USDOL/ETA; CC BY 4.0), set to the level of the pay that country\'s job ads post here.'
/** The credit for a country's estimate: ILOSTAT's, or the national statistics used where ILOSTAT has none. */
export function worldSalaryCredits(country: string): string {
  if (country === 'TWN') return WORLD_SALARY_CREDITS.replace('International Labour Organization earnings by occupation group (ILOSTAT; CC BY 4.0)',
    "Taiwan's Ministry of Labor Occupational Wage Survey (data.gov.tw; Open Government Data License, version 1)")
  if (country === 'HKG') return WORLD_SALARY_CREDITS.replace('International Labour Organization earnings by occupation group (ILOSTAT; CC BY 4.0)',
    "Hong Kong Census and Statistics Department earnings by occupation group (General Household Survey; Annual Earnings and Hours Survey)")
  return WORLD_SALARY_CREDITS
}
export const TAIWAN_SALARY_CREDITS = "Estimated from Taiwan's Ministry of Labor Occupational Wage Survey (data.gov.tw; Open Government Data License, "
  + "version 1): the average regular pay of the occupation its title matches (or, for an ad from Taiwan's public job bank, its category's), "
  + 'set to the level of the pay Taiwanese job ads post here.'

type Percentiles = Array<number | null>
interface WageRow { H: Percentiles; A: Percentiles; occupation?: string; employment?: number | null }
/** Estimates outside the US (python/world_wages.py, exported by export_salary_data.py). */
interface WorldData {
  version: string
  /** SOC 2018 -> ISCO-08 major group digit. */
  socGroups: Record<string, string>
  /** 'group|digit', 'skill|L2' or 'total|' -> the US employment-weighted annual mean of that set. */
  usMean: Record<string, number>
  /** 'ISO3|kind|key' -> [annual mean today, the figure's year, currency]. */
  figures: Record<string, [number, number, string]>
  /** Lower-case country name -> ISO3. */
  countries: Record<string, string>
  /** ISO3 -> the country's level from its own job ads. */
  calibration: Record<string, number>
  /** ISCO-08 unit group -> the SOC with the most US jobs. */
  iscoSoc: Record<string, string>
  /** Per ESCO language: [normalised label, ISCO-08 unit group], in Python's index order. */
  escoTitles: Record<string, Array<[string, string]>>
  /** ISO3 -> the ESCO languages its titles are written in (English is tried after them everywhere). */
  countryLanguages: Record<string, string[]>
  /** Taiwanese titles in Chinese (python/world_wages.TaiwanTitles): the survey's occupations and what each is matched by. */
  taiwan?: {
    categories: Array<[string, string, number]>
    forms: Array<[string, number]>
    noise: string[]
    minScore: number
    highPay: number
    highPayScore: number
    spread: [number, number]
    /** Taiwan's job bank's categories: [its occupation's index, the indexes of those its ads' titles agree with] (version 9). */
    jobBankCategories?: Record<string, [number, number[]]>
  }
  /** Labels too general to count for a cleaned title (python/world_wages.GENERIC_LABELS). */
  genericLabels?: string[]
  /** ESCO occupation id -> [ISCO-08 unit group, ESCO's title]: the occupation a source coded (version 10). */
  escoCodes?: Record<string, [string, string]>
  /** Per compounding language: the occupation heads a compound word may end in (python/world_wages.COMPOUND_HEADS). */
  compoundHeads?: Record<string, string[]>
}

interface SalaryData {
  /** The pay estimates' version (python/salary_estimate.VERSION). */
  version?: string
  minScore: number
  percentiles: string[]
  titles: Array<[string, string]>
  national: Record<string, WageRow>
  state: Record<string, WageRow>
  world?: WorldData
}

/** A job's estimated pay outside the US, in the country's currency. */
export interface WorldSalaryEstimate {
  soc: string
  matchedTitle: string
  score: number
  /**
   * 'exact' / 'fuzzy' on O*NET's titles, 'esco-exact' / 'esco-fuzzy' on ESCO's labels, 'esco-local' / 'esco-compound' on
   * them with the title's local noise taken out (localTitle) or by its compound word's head.
   */
  how: string
  country: string
  /** Which figure: ILOSTAT's for the occupation group, its skill level or all employees, or (Taiwan) the occupation's own. */
  figure: 'group' | 'skill' | 'total' | 'occupation'
  figureYear: number
  currency: string
  calibration: number
  level: string
  occupation: string
  yearLow: number
  yearMid: number
  yearHigh: number
}

// Cyrillic (Bulgarian) and Greek letters in Latin ones, for ESCO's labels and titles alike (python/world_wages.latin): the
// title normaliser keeps only a-z.
const TRANSLITERATION: Record<string, string> = Object.fromEntries([
  ...[...'абвгдезийклмнопрстуфхцчшщъьюяёэыі'].map((letter, i) => [letter, ['a', 'b', 'v', 'g', 'd', 'e', 'z', 'i', 'y', 'k', 'l', 'm', 'n', 'o', 'p', 'r', 's',
    't', 'u', 'f', 'h', 'ts', 'ch', 'sh', 'sht', 'a', 'y', 'yu', 'ya', 'e', 'e', 'y', 'i'][i]]),
  ['ж', 'zh'],
  ...[...'αβγδεζηθικλμνξοπρσςτυφχψω'].map((letter, i) => [letter, ['a', 'v', 'g', 'd', 'e', 'z', 'i', 'th', 'i', 'k', 'l', 'm', 'n', 'x', 'o', 'p', 'r', 's',
    's', 't', 'y', 'f', 'ch', 'ps', 'o'][i]]),
])

/** A title as ESCO matching reads it: accents folded, lower case, Cyrillic and Greek in Latin letters. */
function latin(text: string): string {
  return [...foldAccents(text.toLowerCase())].map((letter) => TRANSLITERATION[letter] ?? letter).join('')
}

// A title's noise in its country's own languages (python/world_wages.LOCAL_NOISE, LOCAL_CUTS and local_title;
// experiments/2026-10-06_world_salary_gaps.ipynb): gender endings, "m/w/d", a share of a week or hours, Swiss diploma
// letters, and a trailing phrase saying where or for whom. Python's \w is any letter: [\p{L}\p{N}_] here.
const LOCAL_NOISE: RegExp[] = [
  /\b(?:[mwfdx]\s*\/\s*){2,3}[mwfdx]\b/gi, /\b(?:all|alle)\s+(?:genders|geschlechter)\b/gi,
  /(?<=[a-zäöüßåæø])(?:\/-?|:|\*|_)(?:in|innen|frau|mann|bursch|kraft)\b/g, /(?<=[a-zäöüß])In(?:nen)?\b/g, /\/-[\p{L}\p{N}_]+/gu,
  /\b\d{1,3}\s*(?:-\s*\d{1,3}\s*)?%/g, /\b\d+(?:[.,]\d+)?(?:\s*-\s*\d+(?:[.,]\d+)?)?\s*(?:h|std|stunden|timer|tim)\b\.?(?:\s*\/\s*[\p{L}\p{N}_]+\.?)?/gu,
  /\b(?:EFZ|EBA|HF|FH|NDS|dipl\.?|H\/F|F\/H)(?=\s|$)/g,
]
const LOCAL_CUTS: Record<string, RegExp> = {
  de: /\s+(?:für\s+(?:unser[\p{L}\p{N}_]*|die|den|das|dem|eine?n?|uns|sofort|\d)|gesucht\b|ab\s+sofort|bei\s+|in\s+(?:Voll|Teil)zeit|im\s+Raum|in\s+(?:der\s+)?Region|(?:in\s+)?(?:Voll|Teil)zeit\b|mit\s+|\d)/u,
  sv: /\s+(?:(?:till|sökes|söker|inom|med|hos)\b|i\s+[A-ZÅÄÖ]|på\s+[A-ZÅÄÖ]|för\s+[A-ZÅÄÖ]|\d)/,
  no: /\s+(?:(?:til|søkes|søker|ved|hos|innen)\b|i\s+[A-ZÆØÅ]|på\s+[A-ZÆØÅ]|\d)/,
  da: /\s+(?:(?:til|søges|søger|hos|ved)\b|i\s+[A-ZÆØÅ]|\d)/,
  nl: /\s+(?:bij\b|voor\s+(?:de|het|een|onze?)\b|in\s+[A-Z]|regio\b|\d)/,
  fr: /\s+(?:pour\s+(?:notre|nos|la|le|les|l')|chez\b|à\s+[A-ZÉ]|en\s+(?:CDI|CDD|alternance)\b|\d)/,
}

// Germany's Federal Employment Agency adds its own name for the occupation in brackets after the employer's title
// (python/world_wages.official_occupation, words_held, WorldEstimator.official_match).
const OFFICIAL_GENDER_FORM = /\/-?\p{L}*(?:in|innen|frau|mann|ärztin)\b/u
const OFFICIAL_NEAR = 0.7

/** The occupation named in the title's last bracket, its gender form and specialism taken out; '' when it isn't one. */
/** The ESCO occupation id a job's source coded it with: its first `esco_occupation` meta pair (python/world_wages.coded_occupation). */
export function codedOccupation(meta: unknown): string | null {
  if (!Array.isArray(meta)) return null
  const pair = meta.find((tag) => Array.isArray(tag) && tag.length === 2 && tag[0] === 'esco_occupation')
  return pair ? String(pair[1]) : null
}

export function officialOccupation(title: string): string {
  const text = String(title ?? '').trimEnd()
  if (!text.endsWith(')')) return ''
  let depth = 0
  let start = text.length - 1
  for (; start >= 0; start -= 1) {
    depth += (text[start] === ')' ? 1 : 0) - (text[start] === '(' ? 1 : 0)
    if (depth === 0) break
  }
  let inner = text.slice(start + 1, -1)
  if (depth !== 0 || !OFFICIAL_GENDER_FORM.test(inner)) return ''
  inner = inner.split(/\s+-\s+/)[0]
  for (const pattern of LOCAL_NOISE) inner = inner.replace(pattern, ' ')
  return inner.replace(/\s+/g, ' ').replace(/^[ \-,;:|/]+|[ \-,;:|/]+$/g, '')
}

/** Every word of an ESCO label is one of the text's: equal, inside one (4+ letters), or one with a gender ending. */
function wordsHeld(label: string, text: string): boolean {
  const mine = text.match(/[a-z]+/g) ?? []
  return (label.match(/[a-z]+/g) ?? []).every((word) => mine.some((m) => word === m || (word.length >= 4 && m.includes(word))
    || (word.startsWith(m) && ['in', 'innen'].includes(word.slice(m.length)))))
}

/** A title in its country's languages without its local noise and trailing where-or-for-whom phrase; '' when unchanged. */
export function localTitle(title: string, languages: readonly string[]): string {
  let text = String(title ?? '').replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
  for (const pattern of LOCAL_NOISE) text = text.replace(pattern, ' ')
  // Two occupations joined by a bare slash ("Verkäufer/Kassierer") are two parts.
  text = text.replace(/(?<=[\p{L}\p{N}_])\/(?=[A-ZÄÖÜÅÆØ])/gu, ' - ')
  for (const language of languages) {
    const cut = LOCAL_CUTS[language]
    if (cut) text = text.split(cut)[0]
  }
  text = text.replace(/\s+/g, ' ').replace(/^[ \-,;:|]+|[ \-,;:|]+$/g, '')
  return text && text.toLowerCase() !== String(title ?? '').trim().toLowerCase() ? text : ''
}

// Taiwanese titles in Chinese (python/world_wages.taiwan_title, TaiwanTitles; experiments/2026-10-06_world_salary_taiwan_chinese):
// the title's Chinese words, matched by character 1-2-gram TF-IDF cosine (scikit-learn's: smooth idf, sublinear tf, l2) to
// the wage survey's occupations.
const CJK = /[\u4e00-\u9fff]/g

/** A Chinese title's occupation words: outside brackets, its part with the most Chinese characters, without hiring words. */
export function taiwanTitle(title: string, noise: readonly string[]): string {
  const text = String(title ?? '').replace(/【[^】]*】|《[^》]*》|\[[^\]]*\]|[(（][^)）]*[)）]/g, ' ')
  const parts = text.split(/[-_－–—/／|]/).filter((part) => part.trim())
  let best = parts[0] ?? ''
  for (const part of parts) if ((part.match(CJK) ?? []).length > (best.match(CJK) ?? []).length) best = part
  for (const word of [...noise].sort((a, b) => b.length - a.length)) best = best.split(word).join(' ')
  return (best.match(/[\u4e00-\u9fff]+/g) ?? []).join(' ')
}

/** scikit-learn's 'char' n-grams: whitespace runs as one space, every 1- and 2-character slice. */
function charGrams(text: string): string[] {
  const t = text.toLowerCase().replace(/\s\s+/g, ' ')
  const chars = [...t]
  const out: string[] = []
  for (let n = 1; n <= 2; n += 1) for (let i = 0; i + n <= chars.length; i += 1) out.push(chars.slice(i, i + n).join(''))
  return out
}

class TaiwanTitleMatcher {
  private readonly idf = new Map<string, number>()
  private readonly postings = new Map<string, { forms: number[]; weights: number[] }>()

  constructor(private readonly data: NonNullable<WorldData['taiwan']>) {
    const counts = data.forms.map(([form]) => {
      const c = new Map<string, number>()
      for (const gram of charGrams(form)) c.set(gram, (c.get(gram) ?? 0) + 1)
      return c
    })
    const df = new Map<string, number>()
    for (const c of counts) for (const gram of c.keys()) df.set(gram, (df.get(gram) ?? 0) + 1)
    for (const [gram, n] of df) this.idf.set(gram, Math.log((1 + counts.length) / (1 + n)) + 1)
    counts.forEach((c, index) => {
      const weights = [...c].map(([gram, tf]) => [gram, (1 + Math.log(tf)) * this.idf.get(gram)!] as const)
      const norm = Math.sqrt(weights.reduce((sum, [, w]) => sum + w * w, 0)) || 1
      for (const [gram, w] of weights) {
        const posting = this.postings.get(gram) ?? { forms: [], weights: [] }
        posting.forms.push(index)
        posting.weights.push(w / norm)
        this.postings.set(gram, posting)
      }
    })
  }

  /** The survey occupation for a title, or null: no Chinese words, a score under minScore, or a high-paid one under highPayScore. */
  match(title: string): { index: number; name: string; group: string; monthly: number; score: number } | null {
    const text = taiwanTitle(title, this.data.noise)
    if (!text) return null
    const counts = new Map<string, number>()
    for (const gram of charGrams(text)) if (this.idf.has(gram)) counts.set(gram, (counts.get(gram) ?? 0) + 1)
    const weights = [...counts].map(([gram, tf]) => [gram, (1 + Math.log(tf)) * this.idf.get(gram)!] as const)
    const norm = Math.sqrt(weights.reduce((sum, [, w]) => sum + w * w, 0))
    if (!norm) return null
    const scores = new Map<number, number>()
    for (const [gram, w] of weights) {
      const posting = this.postings.get(gram)!
      for (let i = 0; i < posting.forms.length; i += 1) scores.set(posting.forms[i], (scores.get(posting.forms[i]) ?? 0) + (w / norm) * posting.weights[i])
    }
    let best: { index: number; score: number } | null = null
    for (const [index, score] of scores) if (!best || score > best.score || (score === best.score && index < best.index)) best = { index, score }
    if (!best) return null
    const index = this.data.forms[best.index][1]
    const [name, group, monthly] = this.data.categories[index]
    const ok = best.score >= this.data.minScore && (monthly <= this.data.highPay || best.score >= this.data.highPayScore)
    return ok ? { index, name, group, monthly, score: best.score } : null
  }
}

// ILO skill levels of the ISCO-08 major groups (python/world_wages.SKILL).
const SKILL: Record<string, string> = { 1: 'L3-4', 2: 'L3-4', 3: 'L3-4', 4: 'L2', 5: 'L2', 6: 'L2', 7: 'L2', 8: 'L2', 9: 'L1' }

export interface SalaryEstimate {
  soc: string | null
  matchedTitle: string
  score: number
  how: 'exact' | 'fuzzy' | 'none' | 'empty'
  state: string | null
  us: boolean
  level: string
  /** Where the wages come from: the state's figures, or national ones. */
  area?: 'state' | 'national'
  occupation?: string
  hourLow?: number
  hourMid?: number
  hourHigh?: number
  yearLow?: number
  yearMid?: number
  yearHigh?: number
}

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
// Gzipped since the world data (ESCO's titles) made it 18 MB; a plain .json (a fresh export) is read too.
const DATA_FILES = ['../../data/salary/salary_data.json.gz', '../data/salary/salary_data.json.gz', '../../data/salary/salary_data.json', '../data/salary/salary_data.json']
  .map((file) => path.resolve(moduleDir, file))

// ── Titles ───────────────────────────────────────────────────────────────────────────────────────
// Words that say how senior a job is, not what it is ("associate", "chief" and "head" stay: Sales Associate, Fire Chief).
const SENIORITY_WORDS = 'senior|sr|junior|jr|lead|principal|staff|entry[\\s-]*level|entry|trainee|apprentice|intern|internship|mid[\\s-]*level'
const NOISE = [
  /\([^)]*\)/g, /\[[^\]]*\]/g, /\$[\d,.]+[kK]?(\s*-\s*\$?[\d,.]+[kK]?)?(\s*\/\s*\w+)?/g,
  new RegExp('\\b(up to|sign[\\s-]*on bonus|bonus|remote|hybrid|on[\\s-]*site|onsite|full[\\s-]*time|part[\\s-]*time|per diem|prn|travel|temporary|temp|contract|seasonal|'
    + 'days?|nights?|evenings?|weekends?|overnight|shifts?|1st|2nd|3rd|first|second|third|fte|w2|1099|hiring immediately|urgently hiring|now hiring|new grad)\\b', 'g'),
  /\b(i{1,3}|iv|v)\s*$/g, /\b[1-4]\s*$/g, /\blevel\s*\d\b/g,
]
const SPLITTERS = /\s+[-–—|/]\s+|,\s+|:\s+/

// US titles' shorthand, and where and which store a retailer's title adds after the job (python/salary_estimate
// ABBREVIATIONS, PLACE_TAIL, STORE_CODE, clean_us_title; experiments/2026-10-06_us_salary_titles.ipynb).
const ABBREVIATIONS: Record<string, string> = {
  asst: 'assistant', assoc: 'associate', mgr: 'manager', mngr: 'manager', mgmt: 'management', supv: 'supervisor', supvr: 'supervisor',
  coord: 'coordinator', rep: 'representative', reps: 'representatives', spec: 'specialist', svc: 'service', svcs: 'services',
  cust: 'customer', engr: 'engineer', ft: '', pt: '',
}
const PLACE_TAIL = /\s+(?:[Ii][Nn]|[Aa][Tt])\s+[A-Za-z][\p{L}\p{N}_ .'&-]*?\s(?:[A-Z]{2}|#?[A-Z]?\d{3,})\s*$/u   // Python's \w: any letter
const STORE_CODE = /(?<![\p{L}\p{N}_$])#?[A-Z]?\d{4,}\b/gu

/** A title without its place-and-store tail and store codes, its shorthand spelled out. */
function cleanUsTitle(title: string): string {
  const text = String(title ?? '').replace(PLACE_TAIL, '').replace(STORE_CODE, ' ')
  return text.replace(/[A-Za-z]+/g, (word) => ABBREVIATIONS[word.toLowerCase()] ?? word)
}

/** A title (or one part of it) reduced to its occupation words, as python/salary_estimate.normalize_title. */
export function normalizeTitle(title: string): string {
  let text = String(title ?? '').toLowerCase().split('&').join(' and ')
  text = text.replace(/\([^)]*\)|\[[^\]]*\]/g, ' ').trim()
  // A shift lead runs a shift: one word, so neither the schedule word nor the seniority word takes it away.
  text = text.replace(/\bshift\s+(?:lead|leader|supervisor)s?\b/g, 'shiftlead')
  for (const pattern of NOISE) text = text.replace(pattern, ' ')
  text = text.replace(new RegExp(`\\b(${SENIORITY_WORDS})\\b\\.?`, 'g'), ' ')
  text = text.replace(/[^a-z0-9+ ]/g, ' ').replace(/\s+/g, ' ').trim()
  return text.replace(/\s+(i{1,3}|iv|[1-4])$/, '')
}

/** The whole title, then each part between dashes, slashes, commas or colons (places and shifts sit there). */
export function titleCandidates(title: string): string[] {
  const text = cleanUsTitle(String(title ?? '')).replace(/\([^)]*\)|\[[^\]]*\]/g, ' ')
  const parts = text.split(SPLITTERS).filter((part) => part.trim()).map(normalizeTitle)
  const out: string[] = []
  for (const candidate of [normalizeTitle(text), ...parts.slice(0, 4)]) {
    if (candidate && !out.includes(candidate)) out.push(candidate)
  }
  return out
}

/** scikit-learn's char_wb n-grams (3-5): per word padded with spaces; a short word counts once. */
function charWbNgrams(text: string): string[] {
  const out: string[] = []
  for (const word of text.replace(/\s\s+/g, ' ').split(/\s+/).filter(Boolean)) {
    const w = ` ${word} `
    for (let n = 3; n <= 5; n += 1) {
      let offset = 0
      out.push(w.slice(offset, offset + n))
      while (offset + n < w.length) {
        offset += 1
        out.push(w.slice(offset, offset + n))
      }
      if (offset === 0) break
    }
  }
  return out
}

function termCounts(text: string): Map<string, number> {
  const counts = new Map<string, number>()
  for (const gram of charWbNgrams(text)) counts.set(gram, (counts.get(gram) ?? 0) + 1)
  return counts
}

class TitleMatcher {
  private readonly exact = new Map<string, string>()

  /** The code an exact (normalised) title is filed under. */
  codeOf(key: string): string | undefined {
    return this.exact.get(key)
  }

  private readonly keys: string[] = []
  private readonly idf = new Map<string, number>()
  /** Per n-gram: the titles containing it and their L2-normalised TF-IDF weight. */
  private readonly postings = new Map<string, { titles: number[]; weights: number[] }>()
  private readonly cache = new Map<string, { soc: string | null; title: string; score: number; how: SalaryEstimate['how'] }>()
  // nearest()'s per-title running sums, reused between calls (2026-10-17, the server optimizer: a Map<number, number> of
  // sums made nearest ~2 ms a title, most of a search's pay estimates). `touched` lists the titles summed this call and
  // `mark` holds the call's stamp for each, so a sum is reset when first touched, never read stale from a previous call.
  private sums = new Float64Array(0)
  private mark = new Uint32Array(0)
  private touched = new Int32Array(0)
  private stamp = 0

  constructor(titles: Array<[string, string]>) {
    for (const [title, soc] of titles) {
      if (!this.exact.has(title)) this.keys.push(title)
      this.exact.set(title, soc)
    }
    const docCounts = this.keys.map(termCounts)
    const df = new Map<string, number>()
    for (const counts of docCounts) for (const gram of counts.keys()) df.set(gram, (df.get(gram) ?? 0) + 1)
    const n = this.keys.length
    for (const [gram, count] of df) this.idf.set(gram, Math.log((1 + n) / (1 + count)) + 1)
    docCounts.forEach((counts, index) => {
      const weights = [...counts].map(([gram, tf]) => [gram, (1 + Math.log(tf)) * this.idf.get(gram)!] as const)
      const norm = Math.sqrt(weights.reduce((sum, [, w]) => sum + w * w, 0)) || 1
      for (const [gram, w] of weights) {
        let posting = this.postings.get(gram)
        if (!posting) this.postings.set(gram, (posting = { titles: [], weights: [] }))
        posting.titles.push(index)
        posting.weights.push(w / norm)
      }
    })
  }

  /** The most similar O*NET title to one candidate (cosine), or null when it shares no n-gram with any. */
  private nearest(candidate: string): { index: number; score: number } | null {
    const weights = [...termCounts(candidate)].filter(([gram]) => this.idf.has(gram)).map(([gram, tf]) => [gram, (1 + Math.log(tf)) * this.idf.get(gram)!] as const)
    const norm = Math.sqrt(weights.reduce((sum, [, w]) => sum + w * w, 0))
    if (!norm) return null
    // The same sums as a Map of title -> score would hold, added in the same order (so the same floating-point values);
    // the best is the highest score, ties to the lowest index, which doesn't depend on the order titles are visited in.
    const size = this.keys.length
    if (this.sums.length !== size) {
      this.sums = new Float64Array(size)
      this.mark = new Uint32Array(size)
      this.touched = new Int32Array(size)
      this.stamp = 0
    }
    if (this.stamp >= 0xFFFFFFFF) {
      this.mark.fill(0)
      this.stamp = 0
    }
    const stamp = (this.stamp += 1)
    const sums = this.sums
    const mark = this.mark
    const touched = this.touched
    let touchedCount = 0
    for (const [gram, w] of weights) {
      const posting = this.postings.get(gram)!
      const titles = posting.titles
      const postingWeights = posting.weights
      const scale = w / norm
      for (let i = 0; i < titles.length; i += 1) {
        const title = titles[i]
        if (mark[title] !== stamp) {
          mark[title] = stamp
          sums[title] = 0
          touched[touchedCount++] = title
        }
        sums[title] = sums[title] + scale * postingWeights[i]
      }
    }
    let best: { index: number; score: number } | null = null
    for (let t = 0; t < touchedCount; t += 1) {
      const index = touched[t]
      const score = sums[index]
      if (!best || score > best.score || (score === best.score && index < best.index)) best = { index, score }
    }
    return best
  }

  /** The occupation for a title: the first candidate with an exact match, else the best-scoring candidate. */
  match(title: string): { soc: string | null; title: string; score: number; how: SalaryEstimate['how'] } {
    const cached = this.cache.get(title)
    if (cached) return cached
    const candidates = titleCandidates(title)
    let result: { soc: string | null; title: string; score: number; how: SalaryEstimate['how'] }
    const exact = candidates.find((candidate) => this.exact.has(candidate))
    if (exact) {
      result = { soc: this.exact.get(exact)!, title: exact, score: 1, how: 'exact' }
    } else if (candidates.length === 0) {
      result = { soc: null, title: '', score: 0, how: 'empty' }
    } else {
      result = { soc: null, title: '', score: 0, how: 'none' }
      for (const candidate of candidates) {
        const best = this.nearest(candidate)
        if (best && (result.how === 'none' || best.score > result.score)) {
          result = { soc: this.exact.get(this.keys[best.index])!, title: this.keys[best.index], score: best.score, how: 'fuzzy' }
        }
      }
    }
    if (this.cache.size > 100_000) this.cache.clear()
    this.cache.set(title, result)
    return result
  }
}

// ── Places ───────────────────────────────────────────────────────────────────────────────────────
const STATES: Record<string, string> = {
  alabama: 'AL', alaska: 'AK', arizona: 'AZ', arkansas: 'AR', california: 'CA', colorado: 'CO', connecticut: 'CT',
  delaware: 'DE', 'district of columbia': 'DC', 'washington dc': 'DC', 'washington d c': 'DC', florida: 'FL', georgia: 'GA',
  hawaii: 'HI', idaho: 'ID', illinois: 'IL', indiana: 'IN', iowa: 'IA', kansas: 'KS', kentucky: 'KY', louisiana: 'LA',
  maine: 'ME', maryland: 'MD', massachusetts: 'MA', michigan: 'MI', minnesota: 'MN', mississippi: 'MS', missouri: 'MO',
  montana: 'MT', nebraska: 'NE', nevada: 'NV', 'new hampshire': 'NH', 'new jersey': 'NJ', 'new mexico': 'NM', 'new york': 'NY',
  'north carolina': 'NC', 'north dakota': 'ND', ohio: 'OH', oklahoma: 'OK', oregon: 'OR', pennsylvania: 'PA', 'rhode island': 'RI',
  'south carolina': 'SC', 'south dakota': 'SD', tennessee: 'TN', texas: 'TX', utah: 'UT', vermont: 'VT', virginia: 'VA',
  washington: 'WA', 'west virginia': 'WV', wisconsin: 'WI', wyoming: 'WY', 'puerto rico': 'PR',
}
const STATE_NAMES = Object.keys(STATES).sort((a, b) => b.length - a.length)
const CODES = new Set(Object.values(STATES))
const CITIES: Record<string, string> = {
  'new york city': 'NY', nyc: 'NY', brooklyn: 'NY', manhattan: 'NY', 'san francisco': 'CA', 'los angeles': 'CA', 'san diego': 'CA',
  'san jose': 'CA', oakland: 'CA', 'palo alto': 'CA', 'mountain view': 'CA', sunnyvale: 'CA', seattle: 'WA', bellevue: 'WA',
  redmond: 'WA', boston: 'MA', cambridge: 'MA', chicago: 'IL', austin: 'TX', houston: 'TX', dallas: 'TX', 'san antonio': 'TX',
  denver: 'CO', boulder: 'CO', atlanta: 'GA', miami: 'FL', orlando: 'FL', tampa: 'FL', phoenix: 'AZ', philadelphia: 'PA',
  pittsburgh: 'PA', detroit: 'MI', minneapolis: 'MN', portland: 'OR', 'las vegas': 'NV', 'salt lake city': 'UT', nashville: 'TN',
  charlotte: 'NC', raleigh: 'NC', baltimore: 'MD', 'st louis': 'MO', 'kansas city': 'MO', columbus: 'OH', cleveland: 'OH',
  indianapolis: 'IN', milwaukee: 'WI', 'new orleans': 'LA', honolulu: 'HI', anchorage: 'AK', 'washington, dc': 'DC',
}
const NOT_US = /\b(canada|united kingdom|uk|england|germany|india|australia|mexico|france|ireland|netherlands|spain|brazil|philippines|poland|singapore|japan)\b/i
const escapeRegExp = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** [state code or null, whether the location looks like the US], as python/salary_estimate.us_state. */
export function usState(location: string): [string | null, boolean] {
  const text = String(location ?? '')
  const lower = text.toLowerCase().replace(/[.]/g, '')
  const us = /\b(united states|usa|u s a|us)\b/.test(lower)
  for (const name of STATE_NAMES) {
    if (new RegExp(`\\b${name}\\b`).test(lower) && !(name === 'washington' && /washington,? d ?c/.test(lower))) return [STATES[name], true]
  }
  for (const match of text.matchAll(/(?:^|[,;\s-])\s*([A-Z]{2})\b(?=\s*(?:,|$|\d|;|\s+US\b|\s+USA\b|\s+United))/g)) {
    if (CODES.has(match[1])) return [match[1], true]
  }
  for (const [city, code] of Object.entries(CITIES)) {
    if (new RegExp(`\\b${escapeRegExp(city)}\\b`).test(lower)) return [code, true]
  }
  if (NOT_US.test(text)) return [null, false]
  return [null, us]
}

// ── Seniority and percentiles ────────────────────────────────────────────────────────────────────
const LEVELS: Record<string, string> = { intern: 'PCT10', entry: 'PCT25', mid: 'MEDIAN', senior: 'PCT75', lead: 'PCT90', manager: 'MEDIAN', director: 'PCT90', executive: 'PCT90' }
const NEIGHBOURS: Record<string, [string, string]> = { PCT10: ['PCT10', 'PCT25'], PCT25: ['PCT10', 'MEDIAN'], MEDIAN: ['PCT25', 'PCT75'], PCT75: ['MEDIAN', 'PCT90'], PCT90: ['PCT75', 'PCT90'] }
// Postings called "manager" are mostly first-line roles; the BLS management occupations are managers of whole
// organisations or departments: those postings sit near the 25th percentile.
const MANAGEMENT_LEVELS: Record<string, string> = { mid: 'PCT25', manager: 'PCT25', entry: 'PCT10', senior: 'MEDIAN', lead: 'MEDIAN', director: 'MEDIAN', executive: 'MEDIAN' }

/** The job's level: the stored `seniority` meta tag when present, else words in the title. */
export function seniority(title: string, meta?: unknown): string {
  // A shift lead's occupation is a supervisor's already, so "lead" isn't its level too (the meta reads it as lead as well).
  let t = String(title ?? '').toLowerCase()
  const shiftLead = /\bshift\s+(?:lead|leader)s?\b/.test(t)
  for (const pair of Array.isArray(meta) ? meta : []) {
    if (Array.isArray(pair) && pair.length === 2 && pair[0] === 'seniority' && typeof pair[1] === 'string' && pair[1] in LEVELS
      && !(shiftLead && pair[1] === 'lead')) return pair[1]
  }
  if (shiftLead) t = t.replace(/\bshift\s+(?:lead|leader)s?\b/g, 'shiftlead')
  if (/\bintern(ship)?\b/.test(t)) return 'intern'
  if (/\b(director|vp|vice president|head of)\b/.test(t)) return 'director'
  if (/\b(principal|staff|lead)\b/.test(t)) return 'lead'
  if (/\b(senior|sr\.?|iii|iv)\b/.test(t)) return 'senior'
  if (/\b(junior|jr\.?|entry[\s-]*level|trainee|apprentice|new grad|i)\b/.test(t)) return 'entry'
  return 'mid'
}

/**
 * For one of the title's words (in order) ending in an occupation head: its longest ending that is an exact one-word label,
 * the head itself included (python/world_wages.compound_head: "Zootierpfleger" -> "tierpfleger").
 */
function compoundHead(text: string, matcher: TitleMatcher, heads: readonly string[], generic: ReadonlySet<string>): string | null {
  const byLength = [...heads].sort((a, b) => b.length - a.length)
  for (const word of normalizeTitle(text).match(/[a-z]+/g) ?? []) {
    const head = byLength.find((candidate) => word.endsWith(candidate) && word.length > candidate.length)
    if (!head) continue
    for (let start = 1; start <= word.length - head.length; start += 1) {
      const ending = word.slice(start)
      if (matcher.codeOf(ending) !== undefined && !generic.has(ending)) return ending
    }
  }
  return null
}

// ── Estimates ────────────────────────────────────────────────────────────────────────────────────
class Estimator {
  private readonly titles: TitleMatcher
  /** ESCO's labels, a matcher per language, each built when a job first needs it. */
  private readonly esco = new Map<string, TitleMatcher>()
  private taiwan: TaiwanTitleMatcher | null = null
  private readonly percentileIndex: Record<string, number>

  constructor(private readonly data: SalaryData) {
    this.titles = new TitleMatcher(data.titles)
    this.percentileIndex = Object.fromEntries(data.percentiles.map((p, i) => [p, i]))
  }

  private wages(soc: string, state: string | null): { row: WageRow; area: 'state' | 'national' } | null {
    const stateRow = state ? this.data.state[`${state}|${soc}`] : undefined
    const median = this.percentileIndex.MEDIAN
    if (stateRow && (stateRow.A[median] !== null || stateRow.H[median] !== null)) return { row: stateRow, area: 'state' }
    const national = this.data.national[soc]
    return national ? { row: national, area: 'national' } : null
  }

  estimate(job: { title: string; location: string; meta?: unknown }): SalaryEstimate {
    const match = this.titles.match(job.title)
    const [state, us] = usState(job.location)
    const level = seniority(job.title, job.meta)
    const result: SalaryEstimate = { soc: match.soc, matchedTitle: match.title, score: match.score, how: match.how, state, us, level }
    const found = match.soc && match.score >= this.data.minScore ? this.wages(match.soc, state) : null
    if (!found || !match.soc) return result
    const centre = match.soc.startsWith('11-') && level in MANAGEMENT_LEVELS ? MANAGEMENT_LEVELS[level] : LEVELS[level]
    const [low, high] = NEIGHBOURS[centre]
    // Some occupations are published only yearly (teachers) or only hourly (actors): 2,080 hours a year.
    const value = (kind: 'H' | 'A', p: string) => {
      const own = found.row[kind][this.percentileIndex[p]]
      const other = found.row[kind === 'H' ? 'A' : 'H'][this.percentileIndex[p]]
      return own ?? (other === null ? undefined : kind === 'H' ? other / 2080 : other * 2080)
    }
    Object.assign(result, {
      area: found.area, occupation: this.data.national[match.soc]?.occupation ?? '',
      hourLow: value('H', low), hourMid: value('H', centre), hourHigh: value('H', high),
      yearLow: value('A', low), yearMid: value('A', centre), yearHigh: value('A', high),
    })
    return result
  }

  /** Which version of the pay estimates this data makes (python/salary_estimate.VERSION; '1' before it was stamped). */
  get version(): string {
    return String(this.data.version ?? '1')
  }

  /** The version of the estimates outside the US (python/world_wages.VERSION), when the data has them. */
  get worldVersion(): string | undefined {
    return this.data.world?.version
  }

  /** A job's estimated pay outside the US, or null (no country figures, or no confident title match). */
  estimateWorld(job: { title: string; meta?: unknown; tags?: unknown }, countryName: string | null): WorldSalaryEstimate | null {
    const world = this.data.world
    const area = world && countryName ? world.countries[countryName.trim().toLowerCase()] : undefined
    if (!world || !area) return null
    // Taiwanese titles in Chinese: the wage survey's own occupations and their pay, not English fragments of the title. An ad
    // its job bank files under a category with an occupation takes that one, unless its title's is one the category's own ads
    // agree with (python/world_wages.WorldEstimator.taiwan, version 9).
    const categories = world.taiwan?.jobBankCategories
    const category = area === 'TWN' && categories && Array.isArray(job.tags)
      ? (job.tags as unknown[]).find((tag): tag is string => typeof tag === 'string' && Object.hasOwn(categories, tag))
      : undefined
    if (area === 'TWN' && world.taiwan && ((job.title.match(CJK) ?? []).length >= 2 || category)) {
      if (!this.taiwan) this.taiwan = new TaiwanTitleMatcher(world.taiwan)
      const fromTitle = this.taiwan.match(job.title)
      let found: { name: string; monthly: number; score: number; how: string } | null = fromTitle && { ...fromTitle, how: 'taiwan-survey' }
      if (category && categories && (!fromTitle || !categories[category][1].includes(fromTitle.index))) {
        const [name, , monthly] = world.taiwan.categories[categories[category][0]]
        found = { name, monthly, score: 1, how: 'taiwan-job-bank' }
      }
      const total = world.figures['TWN|total|']
      if (!found || !total) return null
      const calibration = world.calibration['TWN:zh'] ?? 1
      const mid = found.monthly * 12 * calibration
      return {
        soc: '', matchedTitle: found.name, score: found.score, how: found.how, country: 'TWN', figure: 'occupation', figureYear: total[1],
        currency: 'TWD', calibration, level: seniority(job.title, job.meta), occupation: found.name,
        yearLow: mid * world.taiwan.spread[0], yearMid: mid, yearHigh: mid * world.taiwan.spread[1],
      }
    }
    let match = this.titles.match(job.title)
    let soc = match.soc && match.score >= this.data.minScore ? match.soc : null
    let how: string = match.how
    // An occupation the source coded (EURES's ESCO id) stands over the title, so the title's passes below are skipped
    // (python/world_wages.WorldEstimator, coded_occupations='first'; version 10).
    const codedId = codedOccupation(job.meta)
    const coded = codedId && world.escoCodes && Object.hasOwn(world.escoCodes, codedId) ? world.escoCodes[codedId] : undefined
    const codedSoc = coded ? world.iscoSoc[coded[0]] : undefined
    // A title O*NET doesn't match exactly tries ESCO's labels in the country's languages, then English: the best match
    // wins (the first language on a tie), and replaces O*NET's only when it scores higher (python/world_wages.estimate).
    if (!codedSoc && match.score < 1) {
      const folded = latin(job.title)
      let best: ReturnType<TitleMatcher['match']> | null = null
      for (const language of [...(world.countryLanguages[area] ?? []), 'en']) {
        const found = this.escoMatcher(language).match(folded)
        if (found.soc && (!best || found.score > best.score)) best = found
      }
      if (best?.soc && best.score >= this.data.minScore && best.score > match.score && world.iscoSoc[best.soc]) {
        soc = world.iscoSoc[best.soc]
        how = `esco-${best.how}`
        match = { ...best, title: `${best.title} (ESCO ${best.soc})` }
      }
    }
    // Still unmatched: the title without its local noise, in the country's own languages, an exact label only, else (in a
    // compounding language) the occupation head its word ends in (python/world_wages.estimate).
    if (!codedSoc && match.score < this.data.minScore) {
      const text = localTitle(job.title, world.countryLanguages[area] ?? [])
      const generic = new Set(world.genericLabels ?? [])
      const official = world.countryLanguages[area]?.includes('de') ? latin(officialOccupation(job.title)) : ''
      const found = official ? this.officialMatch(official, generic) : null
      if (found && world.iscoSoc[found.code]) {
        soc = world.iscoSoc[found.code]
        how = found.how
        match = { soc: found.code, title: `${found.label} (ESCO ${found.code})`, score: 1, how: 'exact' }
      }
      for (const language of found && world.iscoSoc[found.code] ? [] : world.countryLanguages[area] ?? []) {
        const matcher = this.escoMatcher(language)
        let label = text ? titleCandidates(latin(text)).find((candidate) => matcher.codeOf(candidate) !== undefined) ?? null : null
        let localHow = 'esco-local'
        const heads = world.compoundHeads?.[language]
        if ((!label || generic.has(label)) && heads) {
          label = compoundHead(latin(text || job.title), matcher, heads, generic)
          localHow = 'esco-compound'
        }
        const code = label && !generic.has(label) ? matcher.codeOf(label) : undefined
        if (label && code && world.iscoSoc[code]) {
          soc = world.iscoSoc[code]
          how = localHow
          match = { soc: code, title: `${label} (ESCO ${code})`, score: 1, how: 'exact' }
          break
        }
      }
    }
    if (coded && codedSoc) {
      soc = codedSoc
      how = 'esco-coded'
      match = { soc: coded[0], title: `${coded[1]} (ESCO ${coded[0]})`, score: 1, how: 'exact' }
    }
    const group = soc ? world.socGroups[soc] : undefined
    if (!soc || !group) return null
    const kinds: Array<['group' | 'skill' | 'total', string]> = [['group', group], ['skill', SKILL[group] ?? ''], ['total', '']]
    const found = kinds.map(([kind, key]) => ({ kind, key, figure: world.figures[`${area}|${kind}|${key}`] })).find((entry) => entry.figure)
    const mean = found ? world.usMean[`${found.kind}|${found.key}`] : undefined
    const row = this.data.national[soc]
    const annual = (p: string) => {
      const i = this.percentileIndex[p]
      return row?.A[i] ?? (row?.H[i] === null || row?.H[i] === undefined ? null : row.H[i]! * 2080)
    }
    const median = annual('MEDIAN')
    if (!found || !mean || !median) return null
    const [figure, figureYear, currency] = found.figure
    const level = seniority(job.title, job.meta)
    const centre = soc.startsWith('11-') && level in MANAGEMENT_LEVELS ? MANAGEMENT_LEVELS[level] : LEVELS[level]
    const [low, high] = NEIGHBOURS[centre]
    const ratio = Math.min(2, Math.max(0.5, median / mean))
    const calibration = world.calibration[area] ?? 1
    const value = (p: string) => figure * ratio * calibration * ((annual(p) ?? median) / median)
    return {
      soc, matchedTitle: match.title, score: match.score, how, country: area, figure: found.kind, figureYear, currency, calibration, level,
      occupation: row?.occupation ?? '', yearLow: value(low), yearMid: value(centre), yearHigh: value(high),
    }
  }

  /** The country's ISO3 code when ILOSTAT-based figures exist for it. */
  worldIso(countryName: string | null): string | null {
    const world = this.data.world
    return world && countryName ? world.countries[countryName.trim().toLowerCase()] ?? null : null
  }

  /** The names (as the job's country is named) of the countries that have figures, one name per country. */
  worldCountryNames(): string[] {
    const world = this.data.world
    if (!world) return []
    const seen = new Set<string>()
    const names: string[] = []
    for (const [name, iso] of Object.entries(world.countries)) {
      if (seen.has(iso) || !world.figures[`${iso}|total|`]) continue
      seen.add(iso)
      names.push(name)
    }
    return names
  }

  /**
   * Pay at each level across all occupations, as a multiple of the median (the median across the BLS occupations of
   * the occupation's percentile over its own median): a title that matches no occupation still has a level.
   */
  private genericSpread: Record<string, number> | null = null
  private spread(): Record<string, number> {
    if (this.genericSpread) return this.genericSpread
    const median = this.percentileIndex.MEDIAN
    const result: Record<string, number> = {}
    for (const [p, index] of Object.entries(this.percentileIndex)) {
      const ratios: number[] = []
      for (const row of Object.values(this.data.national)) {
        const mid = row.A[median] ?? (row.H[median] === null || row.H[median] === undefined ? null : row.H[median]! * 2080)
        const own = row.A[index] ?? (row.H[index] === null || row.H[index] === undefined ? null : row.H[index]! * 2080)
        if (mid && own) ratios.push(own / mid)
      }
      ratios.sort((a, b) => a - b)
      result[p] = ratios.length ? ratios[Math.floor(ratios.length / 2)] : 1
    }
    this.genericSpread = result
    return result
  }

  /**
   * An estimate for a title that matches no occupation (or whose occupation has no figure), from the country's average
   * earnings of all employees (ILOSTAT) at the job's level, spread as pay is spread across all US occupations. Used only
   * when the occupation-based estimate gave nothing, so the occupation-based figures are unchanged.
   */
  estimateWorldGeneric(job: { title: string; meta?: unknown }, countryName: string | null): WorldSalaryEstimate | null {
    const world = this.data.world
    const area = this.worldIso(countryName)
    const found = world && area ? world.figures[`${area}|total|`] : undefined
    if (!world || !area || !found) return null
    const [figure, figureYear, currency] = found
    const level = seniority(job.title, job.meta)
    const spread = this.spread()
    const [low, high] = NEIGHBOURS[LEVELS[level]]
    const calibration = world.calibration[area] ?? 1
    const value = (p: string) => figure * calibration * (spread[p] ?? 1)
    return {
      soc: '', matchedTitle: '', score: 0, how: 'country-total', country: area, figure: 'total', figureYear, currency, calibration, level,
      occupation: 'All occupations', yearLow: value(low), yearMid: value(LEVELS[level]), yearHigh: value(high),
    }
  }

  /** The same for the US, from the all-employee mean of the US figures (dollars a year). */
  estimateUsGeneric(job: { title: string; meta?: unknown }): { level: string; yearLow: number; yearMid: number; yearHigh: number } | null {
    const mean = this.data.world?.usMean['total|']
    if (!mean) return null
    const level = seniority(job.title, job.meta)
    const spread = this.spread()
    const [low, high] = NEIGHBOURS[LEVELS[level]]
    return { level, yearLow: mean * (spread[low] ?? 1), yearMid: mean * (spread[LEVELS[level]] ?? 1), yearHigh: mean * (spread[high] ?? 1) }
  }

  /** The agency's occupation (German, folded): an exact label, else an occupation head, else a near one whose words it holds. */
  private officialMatch(official: string, generic: ReadonlySet<string>): { code: string; label: string; how: string } | null {
    const matcher = this.escoMatcher('de')
    const exact = titleCandidates(official).find((candidate) => matcher.codeOf(candidate) !== undefined && !generic.has(candidate))
    if (exact) return { code: matcher.codeOf(exact)!, label: exact, how: 'esco-official' }
    const head = compoundHead(official, matcher, this.data.world?.compoundHeads?.de ?? [], generic)
    if (head) return { code: matcher.codeOf(head)!, label: head, how: 'esco-official-head' }
    const near = matcher.match(official)
    if (near.soc && near.score >= OFFICIAL_NEAR && !generic.has(near.title) && wordsHeld(near.title, normalizeTitle(official))) {
      return { code: near.soc, label: near.title, how: 'esco-official-near' }
    }
    return null
  }

  /** ESCO's labels in one language, built when a job first needs them. */
  private escoMatcher(language: string): TitleMatcher {
    let matcher = this.esco.get(language)
    if (!matcher) this.esco.set(language, (matcher = new TitleMatcher(this.data.world?.escoTitles[language] ?? [])))
    return matcher
  }

  /** The occupation's national median annual pay (to pick hourly or yearly display). */
  annualMedian(soc: string): number | null {
    return this.data.national[soc]?.A[this.percentileIndex.MEDIAN] ?? null
  }
}

let estimator: Estimator | null | undefined

/** The estimator, built on first use (a second or two: the title index), or null when its data file is missing. */
export function getSalaryEstimator(): Estimator | null {
  if (estimator === undefined) {
    // SALARY_DATA_FILE points somewhere else (tests, a fresh export).
    const file = [process.env.SALARY_DATA_FILE?.trim(), ...DATA_FILES].find((candidate) => candidate && existsSync(candidate))
    const read = (name: string) => (name.endsWith('.gz') ? gunzipSync(readFileSync(name)).toString('utf8') : readFileSync(name, 'utf8'))
    estimator = file ? new Estimator(JSON.parse(read(file)) as SalaryData) : null
    if (!file) console.warn(`[Salary] No salary data (run python/export_salary_data.py). Checked: ${DATA_FILES.join(', ')}`)
  }
  return estimator
}

export type { Estimator }
