// The scorecard tray's citations (the owner's call, 2026-10-05): each cited source as served, with what the research searched
// for and the day it ran, and the tray's "found in web search" wording dated ("... as of Oct 5, 2026"; the owner, 2026-10-06:
// "say 'web search' instead of 'research' or 'audit'. Make 'found in web search as of X date' the standard wording").
import { getCacheDb } from '../../database/connection.js'
import { SCORE_NAMES, type CitedSource, type ScoreName, type ScorecardAnswers, type ScorecardConfig } from './CompanyScorecard.js'
import { loadResearchConfig } from './EmployerResearch.js'
import { numberSourceOf } from './NumberFacts.js'

export const PUBLIC_RESEARCH = 'found in search'

/**
 * The tray's one phrase for where something was found (2026-10-18, the owner: "Make sure to write everything so that it
 * includes 'found in search'. Also rename 'found in evidence' -> 'found in search'"). The scorecard, the layers and the
 * model's rubric keep their own words (the rubric's change answers); what a visitor reads says "found in search".
 */
export function searchPhrased(text: string): string {
  return text
    .replace(/found in (?:public )?web search(?: results)?/gi, PUBLIC_RESEARCH)
    .replace(/found in search results/gi, PUBLIC_RESEARCH)
    .replace(/(?:found|identified) in (?:the )?(?:evidence|public web research)/gi, PUBLIC_RESEARCH)
    // "in the search results", never "in the evidence" (2026-10-19, the owner; the summaries' rule, SearchResultsWording.ts)
    .replace(/\b(in|from) (?:the|its) evidence\b/gi, (_m, prep: string) => `${prep} the search results`)
    .replace(/\b(?:no|an?) evidence item\b/gi, (m) => (m.toLowerCase().startsWith('no') ? 'No source found in search' : 'a source found in search'))
    .replace(/\b(?:its|the) evidence (counts|shows|states|gives|names|holds|says|reports|lists)\b/gi, (_m, verb: string) => `sources found in search ${verb.replace(/s$/, '')}`)
    .replace(/\b(?:its|the) evidence\b/gi, 'sources found in search')
    .replace(/\bweb search\b/gi, 'search')
    .replace(/\bfound found in search\b/gi, PUBLIC_RESEARCH)
}

// Sections that aren't a web search: what was looked up instead.
const LOOKUPS: Array<[RegExp, string]> = [
  [/^Public records/i, 'Public records under its name: filings, inspections, enforcement and court records'],
  [/^Pay data/i, "This site's own measure of the pay in its job ads"],
]

/** What found a section's results: its search phrasings with the employer's name in them, or the records looked up. */
export function searchesFor(section: string | undefined, employerName: string): string[] | undefined {
  if (!section) return undefined
  const lookup = LOOKUPS.find(([pattern]) => pattern.test(section))
  if (lookup) return [lookup[1]]
  let phrasings: string[] | undefined
  try {
    phrasings = loadResearchConfig().sectionSearches?.[section]
  } catch {
    return undefined
  }
  return phrasings?.map((phrasing) => phrasing.replace(/\{name\}/g, employerName).replace(/\{[a-z_]+\}/g, '').replace(/\s+/g, ' ').trim())
}

/** "2026-10-05" -> "Oct 5, 2026". */
export function asOfLabel(day: string): string {
  const date = new Date(`${day}T00:00:00Z`)
  return Number.isNaN(date.getTime()) ? day : date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
}

const isCitedSource = (node: Record<string, unknown>) => typeof node.url === 'string' && typeof node.domain === 'string' && typeof node.n === 'number'

/**
 * A tray or breakdown as served: every cited source with the searches behind its section and the day the research ran
 * (`retrieved`), and "found in web search" dated with that day. Without a day, the wording stays undated.
 */
export function withCitationContext<T>(value: T, employerName: string, evaluatedAt?: string): T {
  const asOf = evaluatedAt ? asOfLabel(evaluatedAt) : ''
  const walk = (node: unknown): unknown => {
    if (typeof node === 'string') {
      const phrased = searchPhrased(node)
      return asOf ? phrased.split(PUBLIC_RESEARCH).join(`${PUBLIC_RESEARCH} as of ${asOf}`) : phrased
    }
    if (Array.isArray(node)) return node.map(walk)
    if (node && typeof node === 'object') {
      const record = node as Record<string, unknown>
      const out: Record<string, unknown> = {}
      for (const [key, item] of Object.entries(record)) out[key] = walk(item)
      if (isCitedSource(record)) {
        const search = searchesFor(typeof record.section === 'string' ? record.section : undefined, employerName)
        if (search?.length) out.search = search
        if (evaluatedAt) out.retrieved = evaluatedAt
      }
      return out
    }
    return node
  }
  return walk(value) as T
}

// ── The passage behind each answer (the owner's ask, 2026-10-05: "cite the exact block of text used to derive the medal") ──
const EVIDENCE_ITEM = /^\[(\d+)\]\s+\S+?(?:,\s*\d{4}-\d{2}-\d{2})?:\s*(.*?)(?:\s+<https?:\/\/[^>\s]+>)?$/
const STOPWORDS = new Set(('with that this from have more than about their there which would other also into when what where under over only each ' +
  'such been were they them some none evidence employer cite cites item level answer answers says said year years least most ' +
  'counts count whether because these those your will shall could should within without being does done made make many much').split(' '))

/** Each evidence item's text in a prompt (what the model read), by number. */
export function evidenceTexts(prompt: string): Map<number, string> {
  const out = new Map<number, string>()
  const start = prompt.indexOf('## Research evidence')
  if (start === -1) return out
  for (const line of prompt.slice(start).split('\n')) {
    const match = EVIDENCE_ITEM.exec(line)
    if (match) {
      const at = match[2].indexOf(' — ')
      out.set(Number(match[1]), (at === -1 ? match[2] : match[2].slice(at + 3)).replace(/\s+/g, ' ').trim())
    }
  }
  return out
}

const stem = (word: string) => word.toLowerCase().slice(0, 6)
// A matched passage is short: the block an answer rests on, not the page around it.
export const PASSAGE_CHARS = 280   // 160 and 110 until the owner asked for citations "moderately" longer
const NUMBER_PASSAGE_CHARS = 160
const SHORT_STOPWORDS = new Set('the and for its not but are was has had who any all can one our out per off own may get how via yes'.split(' '))
const cueWords = (text: string) => [...new Set((text.toLowerCase().match(/[a-z][a-z']{2,}/g) ?? [])
  .filter((word) => !STOPWORDS.has(word) && !SHORT_STOPWORDS.has(word)).map(stem))]

/**
 * The window of a text, at most `limit` characters cut at words, that an answer rests on: around the answered number
 * (beside its label's words) when there is one, else where the answer's words (`strong`, then `weak`) are densest.
 * Undefined when nothing in the text matches.
 */
export function passageFor(text: string, cues: { numbers?: string[]; strong?: string; weak?: string }, limit = PASSAGE_CHARS): string | undefined {
  if (!text) return undefined
  const strong = cueWords(cues.strong ?? '')
  const weak = cueWords(cues.weak ?? '').filter((word) => !strong.includes(word))
  // Words split at anything not a letter ("Work/Life" is two), with where each starts.
  const words = [...text.matchAll(/[A-Za-z][A-Za-z']*/g)].map((match) => ({ at: match.index ?? 0, word: stem(match[0]) }))
  let best = { score: 0, start: -1, end: -1 }
  const numberAt = [...text.matchAll(/(?<![\d.])\d+(?:[.,]\d+)?%?(?![\d])/g)].map((match) => match.index ?? 0)
  for (const number of cues.numbers ?? []) {
    const pattern = new RegExp(`(?<![\\d.])${number.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}(?!\\.?\\d)`, 'g')
    for (const match of text.matchAll(pattern)) {
      const at = match.index ?? 0
      // The label a rating sits beside follows it on review pages ("4.3 Compensation and benefits"), else precedes it.
      const after = words.filter((word) => word.at > at && word.at - at <= 45 && strong.includes(word.word))
      const before = words.filter((word) => word.at < at && at - word.at <= 25 && strong.includes(word.word))
      // The nearer its label's words, the likelier this is the number answered ("3.6 Senior management", not "3.6 Culture").
      const score = 10 + after.reduce((sum, word) => sum + 1 - (word.at - at) / 60, 0) + before.reduce((sum, word) => sum + 1 - (at - word.at) / 60, 0)
      if (score > best.score) {
        // From its label (or the number, when the label follows it) to the next number once the label is in: "4.3
        // Compensation and benefits", not the whole row of ratings.
        let start = after.length > 0 ? at : Math.max(0, at - 25)
        while (start > 0 && /\S/.test(text[start - 1])) start -= 1
        const end = numberAt.find((p) => p > at + number.length && (after.length === 0 || p > after[0].at)) ?? -1
        best = { score, start, end: end !== -1 && end - start <= NUMBER_PASSAGE_CHARS ? end : -1 }
      }
    }
  }
  if (best.start !== -1 && best.end !== -1) {
    const passage = text.slice(best.start, best.end).trim().replace(/[\s,;:(]+$/, '')
    return `${best.start > 0 ? '\u2026' : ''}${passage}\u2026`
  }
  if (best.start !== -1) limit = Math.min(limit, NUMBER_PASSAGE_CHARS)
  if (best.start === -1) {
    for (const from of words) {
      const inside = words.filter((word) => word.at >= from.at && word.at < from.at + limit)
      const score = 2 * new Set(inside.filter((word) => strong.includes(word.word)).map((word) => word.word)).size
        + new Set(inside.filter((word) => weak.includes(word.word)).map((word) => word.word)).size
      if (score > best.score) best = { score, start: from.at, end: -1 }
    }
    if (best.score < 2) return undefined
  }
  // Back to the start of its word, then `limit` characters, ending at a word.
  let start = best.start
  while (start > 0 && /\S/.test(text[start - 1])) start -= 1
  let end = Math.min(text.length, start + limit)
  if (end < text.length) {
    const space = text.lastIndexOf(' ', end)
    if (space > start + limit * 0.6) end = space
  }
  return `${start > 0 ? '…' : ''}${text.slice(start, end).trim()}${end < text.length ? '…' : ''}`
}

const numberForms = (value: number, scale?: number) => {
  const forms = [String(value), value.toFixed(1)]
  if (scale === 100 || (value > 5 && value <= 100)) forms.push(`${Math.round(value)}%`)
  return [...new Set(forms)].sort((a, b) => b.length - a.length)
}

/**
 * For every cited answer (questions, review numbers, list items), the passage of its source that matches it, by item
 * ("audit.regulatory_enforcement", "qualityOfLife.praise_themes:good_pay") and evidence number. Worked out when an answer
 * is saved, from the prompt the model read.
 */
export function citationPassages(config: ScorecardConfig, answers: ScorecardAnswers, prompt: string): Record<string, Record<number, string>> {
  const texts = evidenceTexts(prompt)
  const suffix = config.sourceSuffix
  const labels = config.labels
  const out: Record<string, Record<number, string>> = {}
  const put = (item: string, source: unknown, cues: Parameters<typeof passageFor>[1]) => {
    if (typeof source !== 'number' || !texts.has(source)) return
    const passage = passageFor(texts.get(source)!, cues)
    if (passage) (out[item] ??= {})[source] = passage
  }
  for (const score of SCORE_NAMES) {
    const part = (answers?.[score] ?? {}) as Record<string, any>
    for (const question of config.questions[score] ?? []) {
      const value = part[question.key]
      if (typeof value !== 'string') continue
      const cues = config.citationCues?.[question.key]
      put(`${score}.${question.key}`, part[`${question.key}${suffix}`], {
        strong: `${cues?.levels?.[value] ?? ''} ${labels?.questions[question.key]?.label ?? ''} ${question.key.replace(/_/g, ' ')}`, weak: cues?.ask ?? '' })
    }
    for (const { key, scale } of config.numbers[score] ?? []) {
      const numbersSource = numberSourceOf(config, score, part, key)
      const value = part[key]
      if (typeof value !== 'number') continue
      // A sub-rating's label without "Rating", which every rating on a review page shares ("Management Rating": management).
      const label = (labels?.numbers[key]?.label ?? '').replace(key.startsWith('rating_') ? /\brating\b/gi : /$^/, '')
      put(`${score}.${key}`, numbersSource, { numbers: numberForms(value, scale), strong: `${label} ${key.replace(/^rating_/, '').replace(/_/g, ' ')}` })
    }
    for (const { key } of config.lists[score] ?? []) {
      for (const entry of Array.isArray(part[key]) ? part[key] : []) {
        if (!entry?.item) continue
        put(`${score}.${key}:${entry.item}`, entry.source, { strong: `${labels?.lists[key]?.items[entry.item] ?? ''} ${String(entry.item).replace(/_/g, ' ')}` })
      }
    }
  }
  return out
}

/** The claim checker's quotes for an employer (python/claim_quotes.py), by item and evidence number; empty when none. */
export function claimQuotes(employerKey: string): Map<string, Map<number, string>> {
  const out = new Map<string, Map<number, string>>()
  try {
    const rows = getCacheDb().prepare('SELECT item, n, quote FROM claim_quotes WHERE employer_key = ?').all(employerKey) as Array<{ item: string; n: number; quote: string }>
    for (const row of rows) {
      if (!out.has(row.item)) out.set(row.item, new Map())
      out.get(row.item)!.set(Number(row.n), row.quote)
    }
  } catch {
    // No table yet (python/claim_quotes.py makes it): matched passages only.
  }
  return out
}

/**
 * The tray (or breakdown) with each cited source's passage: the checker's quote for that answer when there is one, else
 * the passage matched when the answer was saved. Rows and steps name their question; a list row's options their item.
 */
export function withPassages<T>(byScore: T, passages: Record<string, Record<string, string>> | undefined, quotes: Map<string, Map<number, string>>): T {
  const mark = (item: string, sources: CitedSource[] | undefined) => (sources ?? []).map((source) => {
    const quote = quotes.get(item)?.get(source.n)
    if (quote) return { ...source, passage: quote, passageKind: 'checked' as const }
    const matched = passages?.[item]?.[String(source.n)]
    return matched ? { ...source, passage: matched, passageKind: 'matched' as const } : source
  })
  const out = { ...(byScore as Record<string, any>) }
  for (const score of SCORE_NAMES) {
    const part = out[score]
    if (!part || typeof part !== 'object') continue
    out[score] = {
      ...part,
      ...(Array.isArray(part.steps) ? { steps: part.steps.map((step: any) => (step?.sources ? { ...step, sources: mark(`${score}.${step.key}`, step.sources) } : step)) } : {}),
      ...(Array.isArray(part.rows) ? {
        rows: part.rows.map((row: any) => ({
          ...row,
          options: (row.options ?? []).map((option: any) => (option?.sources
            ? { ...option, sources: mark(row.kind === 'list' ? `${score}.${row.key}:${option.value}` : `${score}.${row.key}`, option.sources) } : option)),
        })),
      } : {}),
    }
  }
  return out as T
}


// ── The research's day ─────────────────────────────────────────────────────────────────────────────
// A scorecard is saved again when its answer is (a reapply, the tier call), but its research ran when the answer was first
// asked: "identified in public web research as of" must give that day. The first answer asked on the same evidence is
// found by its identity search's results, which neither our own data, the tier call's search nor a reapply changes.
const RESEARCH_MARK = '### What the employer is'
const RESEARCH_SPAN = 1500

interface Queryable { prepare(sql: string): { get(...params: unknown[]): unknown } }

/** The day (YYYY-MM-DD) the research behind an employer's published answer ran, or undefined when it can't be told. */
export function researchDay(employerKey: string, db?: Queryable): string | undefined {
  try {
    const source = db ?? (getCacheDb() as unknown as Queryable)
    const latest = source.prepare(`SELECT prompt FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND applied_at_ms > 0
      ORDER BY answered_at_ms DESC LIMIT 1`).get(employerKey) as { prompt?: string } | undefined
    const prompt = latest?.prompt ?? ''
    const at = prompt.indexOf(RESEARCH_MARK)
    if (at === -1) return undefined
    const first = source.prepare(`SELECT MIN(answered_at_ms) AS at FROM ai_batch_items WHERE task = 'company-ai' AND key = ? AND answered_at_ms > 0
      AND instr(prompt, ?) > 0`).get(employerKey, prompt.slice(at, at + RESEARCH_SPAN)) as { at?: number | null } | undefined
    return first?.at ? new Date(first.at).toISOString().slice(0, 10) : undefined
  } catch {
    return undefined
  }
}
