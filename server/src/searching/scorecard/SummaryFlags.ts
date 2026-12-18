/**
 * N3, the summary yellow flags on the server (guardrails.md, Batch 3; the owner, 2026-10-25: "add yellow flags for summaries that
 * mention severe topics ... and for wrong doing accusatory language. Create a search database of terms to search summaries for &
 * flag them"). The same terms as python/summary_flags.py, read from server/data/summary_flag_terms.json (the one tracked file both
 * sides share). Warns, never fails: nothing here exits or refuses a start.
 *
 * A flag is a sentence of a live summary that holds a term. Attributed when it carries a citation ([N]) or an attribution word
 * (alleged, sued, reported, according to ...); otherwise it is in OUR OWN VOICE (louder). Pure absence statements ("no fraud was
 * found") and the excluded phrases (substance abuse treatment, criminal justice ...) are not flagged.
 *
 * M7 (MedalPurityGuardrails.ts) reuses the file's wrongdoing_language terms for the tray's own words.
 */
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
export const SUMMARY_FLAG_TERMS_FILE = path.resolve(moduleDir, '../../../data/summary_flag_terms.json')

/** The summary columns the scan reads, and the section each one is reported under (python/summary_flags.py SECTIONS). */
export const SUMMARY_SECTIONS: Record<string, string> = {
  ai_summary: 'record', ai_red_flag_summary: 'record', ai_impact_summary: 'impact', employee_qol_summary: 'workplace',
}

const CITATION = /\[(\d+(?:\s*[,;–-]\s*\d+)*)\]/

interface RawTerms {
  version: string
  terms: Array<{ term: string; category: string; variants: string[] }>
  attribution: string
  absence: string
  exclusions: string[]
}

export interface SummaryTerms {
  version: string
  terms: Array<{ term: string; category: string; patterns: RegExp[] }>
  attribution: RegExp
  absence: RegExp
  /** Global, for replace: each excluded phrase is blanked before the terms are searched. */
  exclusions: RegExp[]
  /** The wrongdoing_language variants as one pattern (M7). */
  wrongdoing: RegExp | null
}

let cached: { file: string; terms: SummaryTerms } | null = null

/** The terms, compiled once per file (the file is read at most once per process). */
export function loadSummaryTerms(file = SUMMARY_FLAG_TERMS_FILE): SummaryTerms {
  if (cached && cached.file === file) return cached.terms
  const raw = JSON.parse(readFileSync(file, 'utf8')) as RawTerms
  const wrongdoingVariants = raw.terms.filter((t) => t.category === 'wrongdoing_language').flatMap((t) => t.variants)
  const terms: SummaryTerms = {
    version: raw.version,
    terms: raw.terms.map((t) => ({ term: t.term, category: t.category, patterns: t.variants.map((v) => new RegExp(v, 'i')) })),
    attribution: new RegExp(raw.attribution, 'i'),
    absence: new RegExp(raw.absence, 'i'),
    exclusions: raw.exclusions.map((x) => new RegExp(x, 'gi')),
    wrongdoing: wrongdoingVariants.length > 0 ? new RegExp(wrongdoingVariants.map((v) => `(?:${v})`).join('|'), 'i') : null,
  }
  cached = { file, terms }
  return terms
}

/** A summary's sentences, as python/summary_flags.py splits them (a split after a stop, not after an abbreviation or an initial). */
export function summarySentences(text: string): string[] {
  const out: string[] = []
  for (const part of String(text ?? '').trim().split(/(?<=[.!?])\s+(?=[A-Z"“(])/)) {
    if (out.length > 0 && /(?:\b(?:St|Inc|Co|Cos|Ltd|Corp|Dr|Mr|Mrs|Ms|Jr|Sr|vs|No|approx)|\b[A-Z])\.$/.test(out[out.length - 1])) {
      out[out.length - 1] += ` ${part}`
    } else {
      out.push(part)
    }
  }
  return out.filter((s) => s.length > 0)
}

export interface SummaryHit { term: string; category: string; sentence: string; attributed: boolean }

/** The terms a summary's sentences hold, each sentence once per term. */
export function flagSummary(text: string, terms: SummaryTerms = loadSummaryTerms()): SummaryHit[] {
  const hits: SummaryHit[] = []
  for (const sentence of summarySentences(text)) {
    if (terms.absence.test(sentence)) continue
    let scrubbed = sentence
    for (const exclusion of terms.exclusions) scrubbed = scrubbed.replace(exclusion, ' ')
    const attributed = CITATION.test(sentence) || terms.attribution.test(sentence)
    for (const { term, category, patterns } of terms.terms) {
      if (patterns.some((p) => p.test(scrubbed))) hits.push({ term, category, sentence, attributed })
    }
  }
  return hits
}

export interface SummaryFlag { key: string; section: string; category: string; term: string; own: boolean; sentence: string }
export interface SummaryScan { flags: SummaryFlag[]; employers: number; ownVoice: number; byCategory: Record<string, number> }

/** The yellow flags over stored employers: `summaries` maps each summary column (SUMMARY_SECTIONS) to its text. Never throws on a bad row. */
export function scanSummaries(rows: Iterable<{ key: string; summaries: Record<string, unknown> }>, terms: SummaryTerms = loadSummaryTerms()): SummaryScan {
  const flags: SummaryFlag[] = []
  let employers = 0
  for (const row of rows) {
    employers++
    const seen = new Set<string>()
    for (const [column, section] of Object.entries(SUMMARY_SECTIONS)) {
      for (const hit of flagSummary(String(row.summaries[column] ?? ''), terms)) {
        const id = `${hit.term}\u0000${hit.sentence}`
        if (seen.has(id)) continue
        seen.add(id)
        flags.push({ key: row.key, section, category: hit.category, term: hit.term, own: !hit.attributed, sentence: hit.sentence })
      }
    }
  }
  const byCategory: Record<string, number> = {}
  for (const f of flags) byCategory[f.category] = (byCategory[f.category] ?? 0) + 1
  return { flags, employers, ownVoice: flags.filter((f) => f.own).length, byCategory }
}
