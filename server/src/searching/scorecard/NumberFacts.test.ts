// Numbers first (9.92.0; the owner, 2026-10-20): a level that rests on a number shows the number beside its band, and the
// category ratings may cite their own review page (sub_ratings_source). Tesla's case: Glassdoor's 12,192 reviews give 3.6 and
// nothing more; Indeed's 8,378 give the category ratings; this site's pay measure finds its ads 12% above market pay.
import { describe, expect, it } from 'vitest'
import { gateAnswers, loadScorecardConfig, normalizeAnswers, scorecardMatrix, type EvidenceSource, type ScorecardAnswers } from './CompanyScorecard.js'
import { bandedRating, levelFact, payBandText, payLevelFor, payStated } from './NumberFacts.js'

const config = loadScorecardConfig()

const sources: EvidenceSource[] = [
  { n: 9, domain: 'ca.indeed.com', date: '', title: 'Working at Tesla', url: 'https://ca.indeed.com/cmp/Tesla/reviews', reviewKind: 'main', reviews: 8378 },
  { n: 12, domain: 'glassdoor.com', date: '', title: 'Working at Tesla', url: 'https://www.glassdoor.com/Reviews/Tesla-Reviews-E43129.htm', reviewKind: 'main', reviews: 12192 },
  { n: 95, domain: 'opensourceforgood.example', date: '', title: 'Pay against the market: at market', url: 'https://opensourceforgood.example/legal#estimated-pay',
    section: "Pay data (measured by this site from the employer's own job ads)",
    excerpt: "measured from 110 of this employer's US job ads that post pay: the median ad pays 12% above the market pay for the same occupation" },
] as EvidenceSource[]

const tesla = (): ScorecardAnswers => ({
  audit: { organisation_size: 'large_1000_plus' },
  impact: {},
  qualityOfLife: {
    review_rating: 3.6, review_numbers_source: 12, overall_sentiment: 'positive', overall_sentiment_source: 12,
    sub_ratings_source: 9, rating_work_life_balance: 2.9, rating_pay_benefits: 3.6, rating_job_security: 2.8, rating_management: 2.8,
    rating_culture: 3.2, compensation: 'at_market', compensation_source: 95, pay_vs_market_pct: 12,
  },
})

describe('numbers first', () => {
  it('reads the weighed rating at one decimal, so a rating at its band edge keeps its band', () => {
    expect(bandedRating(3.59996)).toBe(3.6)
    const gated = gateAnswers(config, tesla(), 95, sources).answers
    expect(gated.qualityOfLife.overall_sentiment).toBe('positive')
  })

  it('keeps the category ratings cited to their own page and sets the banded levels from them', () => {
    const gated = gateAnswers(config, tesla(), 95, sources).answers
    expect(gated.qualityOfLife.rating_work_life_balance).toBe(2.9)
    expect(gated.qualityOfLife.work_life_balance).toBe('heavy')
    expect(gated.qualityOfLife.work_life_balance_source).toBe(9)
    expect(gated.qualityOfLife.treatment).toBe('mixed')
    // A category rating with no page of its own, on a page that isn't a main review page, is dropped as before.
    const loose = tesla()
    loose.qualityOfLife.sub_ratings_source = 95
    expect(gateAnswers(config, loose, 95, sources).answers.qualityOfLife.rating_work_life_balance).toBeNull()
  })

  it('says each number with its band', () => {
    const answers = normalizeAnswers(config, gateAnswers(config, tesla(), 95, sources).answers)
    expect(levelFact(config, answers, 'overall_sentiment', sources)).toBe('3.6 out of 5 on glassdoor.com, 12,192 reviews (positive: 3.6 to 4.1 out of 5)')
    expect(levelFact(config, answers, 'work_life_balance', sources)).toBe('Work-life balance 2.9 out of 5 on ca.indeed.com, 8,378 reviews (heavy: under 3.0 out of 5)')
    expect(levelFact(config, answers, 'treatment', sources)).toBe('Management 2.8 and culture 3.2, a mean of 3.0 out of 5 on ca.indeed.com, 8,378 reviews (mixed: 3.0 to 3.5 out of 5)')
    expect(levelFact(config, answers, 'compensation', sources)).toBe(
      "This site's measure: the median posted pay of 110 of its US job ads is 12% above market pay for the same work (at market: from 15% below to 19% above market pay)")
    expect(payLevelFor(12)).toBe('at_market')
    expect(payBandText('below_market')).toBe('below market: more than 15% below market pay')
    expect(payStated('the median ad pays the same as the market pay')).toEqual({ percent: 0 })
  })

  it('puts the facts on the tray rows', () => {
    const gated = gateAnswers(config, tesla(), 95, sources).answers
    const rows = scorecardMatrix(config, gated, sources).qualityOfLife.rows
    const chosen = (key: string) => rows.find((row) => row.key === key)?.options.find((option) => option.chosen)
    expect(chosen('compensation')?.fact).toContain('12% above market pay')
    expect(chosen('rating_work_life_balance')?.fact).toBe('2.9 out of 5 on ca.indeed.com, 8,378 reviews')
    expect(chosen('rating_work_life_balance')?.sources?.[0]?.n).toBe(9)
    expect(chosen('review_rating')?.sources?.[0]?.n).toBe(12)
  })
})

describe('a staff matter\'s treatment floor (9.94.0)', () => {
  it('keeps a worse treatment cited to a matter over the ratings\' band, and says so', () => {
    const answers = tesla()
    answers.qualityOfLife.rating_management = 3.9
    answers.qualityOfLife.rating_culture = 4.0
    answers.qualityOfLife.treatment = 'mixed'
    answers.qualityOfLife.treatment_source = 95
    const gated = gateAnswers(config, answers, 95, sources).answers
    expect(gated.qualityOfLife.treatment).toBe('mixed')
    expect(levelFact(config, gated, 'treatment', sources)).toContain('held at mixed by a matter brought by staff')
  })
})
