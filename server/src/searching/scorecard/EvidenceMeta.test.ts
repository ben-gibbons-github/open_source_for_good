import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { evidenceSources } from './CompanyScorecard.js'
import { reviewCount, reviewKind, textDate } from './EvidenceMeta.js'

// Evidence lines from the stored prompts with the meta python/evidence_meta.py gives them (`--fixture` writes it).
const fixture = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'EvidenceMeta.parity.json'), 'utf8')) as {
  today: string
  cases: Array<{ company: string; ownDomain: string; line: string; expected: Record<string, any> }>
}

describe('EvidenceMeta', () => {
  it('reads evidence items exactly as the Python definition does', () => {
    const today = new Date(`${fixture.today}T12:00:00Z`)
    expect(fixture.cases.length).toBeGreaterThan(100)
    for (const testCase of fixture.cases) {
      const role = [`- Company: ${testCase.company}`, ...(testCase.ownDomain ? [`- Employer's website: ${testCase.ownDomain}`] : [])]
      const [source] = evidenceSources(['## Role Details', ...role, '', '## Research evidence', testCase.line].join('\n'), today)
      const { expected } = testCase
      expect({
        date: source.date, datedFromText: source.datedFromText, reviewKind: source.reviewKind, reviews: source.reviews,
        own: source.own, official: source.official, registry: source.registry, release: source.release,
      }, testCase.line.slice(0, 140)).toEqual({
        date: expected.date, datedFromText: expected.dated_from_text, reviewKind: expected.review_kind, reviews: expected.reviews,
        own: expected.own, official: expected.official, registry: expected.registry, release: expected.release,
      })
    }
  })

  it('tells review pages apart: aggregate pages count, single reviews and narrow filters do not', () => {
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/CBRE-Reviews-E465818.htm')).toBe('main')
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/Employee-Review-CBRE-E465818-RVW104933582.htm')).toBe('single')
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/CBRE-benefit-Reviews-EI_IE465818.0,4_KH5,12.htm')).toBe('filtered')
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/CBRE-Building-Engineer-Reviews-EI_IE465818.0,4_KO5,22.htm')).toBe('role')
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/CBRE-Chicago-Reviews-EI_IE465818.0,4_IL.5,12_IM167.htm')).toBe('place')
    expect(reviewKind('glassdoor.com', 'https://www.glassdoor.com/Reviews/Reddit-United-States-Reviews-EI_IE796358.0,6_IL.7,20_IN1.htm')).toBe('main')
    expect(reviewKind('indeed.com', 'https://www.indeed.com/cmp/Centene/reviews?ftopic=culture')).toBe('filtered')
    expect(reviewKind('indeed.com', 'https://www.indeed.com/cmp/Schnucks/reviews/fun-and-a-great-workout?id=4cf3636ebb907578')).toBe('single')
    expect(reviewKind('yelp.com', 'https://www.yelp.com/biz/actief-interim-turnhout')).toBeNull()
  })

  it('reads review counts, never "out of 5 stars" as five reviews', () => {
    expect(reviewCount('1PACT 3.7 out of 5 stars. 3.7 Follow Write a review * Snapshot * Why Join Us * 38 Reviews * Salaries')).toBe(38)
    expect(reviewCount('7-Eleven 3.4 out of 5 stars. Follow Write a review * 17.4K Reviews * 134 Salaries')).toBe(17400)
    expect(reviewCount('CBRE Reviews 3.8 73% would recommend to a friend (13,146 total reviews)')).toBe(13146)
    expect(reviewCount('Interview Experience & Questions (2026)')).toBeNull()
    // 9.2.6: AmbitionBox's "Reviews by N+ Employees" is a floor; a smaller sub-statistic found first isn't the count.
    expect(reviewCount('FORVIA HELLA Reviews by 700+ Employees | Rated 3.9/5 ... Work from home: based on 52 reviews')).toBe(700)
    expect(reviewCount('NVIDIA Reviews by 700+ Employees | Rated 4.4/5 ... based on 777 reviews')).toBe(777)
    expect(reviewCount('Philips Reviews by 2k+ Employees | Rated 4/5')).toBe(2000)
  })

  it('dates an undated item from its text, never after today', () => {
    expect(textDate('The breach, disclosed on June 3, 2021, exposed 1B records; updated Nov 7, 2022.', new Date('2026-10-03T00:00:00Z'))).toBe('2022-11-07')
    expect(textDate('Scheduled for 2030-01-01.', new Date('2026-10-03T00:00:00Z'))).toBe('')
  })
})
