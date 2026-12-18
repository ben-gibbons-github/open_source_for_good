import { describe, expect, it } from 'vitest'
import { searchResultsWording } from './SearchResultsWording.js'

describe('summaries say "the search results", never "the evidence" (2026-10-19)', () => {
  it('rewrites where things were found', () => {
    expect(searchResultsWording('Web search found no audited accounts for it in the evidence.')).toBe('Web search found no audited accounts for it in the search results.')
    expect(searchResultsWording('No inspection is named in its evidence or in the records.')).toBe('No inspection is named in the search results or in the records.')
    expect(searchResultsWording('The only court record in the evidence is a 2020 federal case.')).toBe('The only court record in the search results is a 2020 federal case.')
  })
  it('keeps the verb in agreement', () => {
    expect(searchResultsWording('It runs clinics, and the evidence shows no fines.')).toBe('It runs clinics, and the search results show no fines.')
    expect(searchResultsWording('The evidence does not say how many it serves.')).toBe('The search results do not say how many it serves.')
    expect(searchResultsWording('but the evidence holds no rating')).toBe('but the search results hold no rating')
    expect(searchResultsWording("the evidence doesn't name one")).toBe("the search results don't name one")
  })
  it('evidence items', () => {
    expect(searchResultsWording('No evidence item names a fine.')).toBe('No search result names a fine.')
    expect(searchResultsWording('An evidence item dates it to 2019.')).toBe('A search result dates it to 2019.')
  })
  it('leaves other uses of the word alone', () => {
    expect(searchResultsWording('Regulators found no evidence of wrongdoing.')).toBe('Regulators found no evidence of wrongdoing.')
    expect(searchResultsWording('It funds evidence-based programmes.')).toBe('It funds evidence-based programmes.')
  })
})

describe('real summary sentences', () => {
  it('reads naturally', () => {
    expect(searchResultsWording('The largest matter in its evidence shows a 2019 settlement, and the evidence gives no later fine.'))
      .toBe('The largest matter in the search results shows a 2019 settlement, and the search results give no later fine.')
    expect(searchResultsWording('Nothing in the prepared evidence or in its filings names a rating.')).toBe('Nothing in the search results or in its filings names a rating.')
    expect(searchResultsWording('No rating in this evidence is dated.')).toBe('No rating in these search results is dated.')
  })
})
