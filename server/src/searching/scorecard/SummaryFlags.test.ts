import { describe, expect, it } from 'vitest'
import { flagSummary, loadSummaryTerms, scanSummaries, summarySentences } from './SummaryFlags.js'
import { accusatory } from './MedalPurityGuardrails.js'

// N3 (guardrails.md, Batch 3): the summary yellow flags. Yellow only: these tests never expect a refusal.
describe('summary yellow flags (N3)', () => {
  const terms = loadSummaryTerms()

  it('reads the shared terms file', () => {
    expect(terms.version).toMatch(/^\d+\.\d+\.\d+$/)
    expect(terms.terms.some((t) => t.term === 'death' && t.category === 'severe_topic')).toBe(true)
    expect(terms.terms.some((t) => t.term === 'fraud' && t.category === 'wrongdoing_language')).toBe(true)
  })

  it('marks a term a source states as attributed', () => {
    const cited = flagSummary('A lawsuit alleged fraud in its payroll [7].', terms)
    expect(cited).toEqual([expect.objectContaining({ term: 'fraud', category: 'wrongdoing_language', attributed: true })])
  })

  it('puts a term in our own voice when no source or citation stands behind it', () => {
    const hits = flagSummary('The company committed fraud against its drivers.', terms)
    expect(hits).toEqual([expect.objectContaining({ term: 'fraud', attributed: false })])
  })

  it('skips pure absence statements and excluded phrases', () => {
    expect(flagSummary('No fraud was found in web search.', terms)).toEqual([])
    expect(flagSummary('Offers substance abuse treatment programs for adults.', terms)).toEqual([])
    expect(flagSummary('Runs a funeral home network in three states.', terms)).toEqual([])
  })

  it('splits sentences the way the Python scanner does (abbreviations and initials do not end one)', () => {
    expect(summarySentences('Acme Inc. was founded in 1990. It reported fraud [2]. Ok.')).toEqual([
      'Acme Inc. was founded in 1990.', 'It reported fraud [2].', 'Ok.',
    ])
  })

  it('counts each term once per employer and section, and reports the own-voice count', () => {
    const scan = scanSummaries([
      { key: 'acme', summaries: { ai_summary: 'It committed fraud. It committed fraud.', ai_impact_summary: 'A death occurred at a site [5].' } },
      { key: 'clean', summaries: { ai_summary: 'Makes steel products for builders [1].' } },
    ], terms)
    expect(scan.employers).toBe(2)
    expect(scan.flags.map((f) => [f.key, f.section, f.term, f.own])).toEqual([
      ['acme', 'record', 'fraud', true],
      ['acme', 'impact', 'death', false],
    ])
    expect(scan.ownVoice).toBe(1)
    expect(scan.byCategory).toEqual({ wrongdoing_language: 1, severe_topic: 1 })
  })

  it('M7 reuses the shared wrongdoing terms for a medal\'s own words', () => {
    // 'racketeering' is in the shared wrongdoing terms only (not in the medal list M7 had before).
    expect(accusatory('Gold: racketeering found in its accounts')).toBe(true)
    expect(accusatory('No fraud found in web search')).toBe(false)
    expect(accusatory('Silver: steady giving to local charities')).toBe(false)
  })
})
