import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { setEmployerLevelForTesting } from './SalaryEstimates.js'
import { addSalaryToTotals, employerSalaryScore, inSalaryBand, jobSalaryScore, postedAnnualUsd, salaryBandOf, salaryModelOf, salaryScoreForModel, salaryScoreFromAnnualUsd, withSalaryScores } from './SalaryScore.js'

const job = (fields: Record<string, unknown>) => ({ name: 'Analyst', location: 'Seattle, WA, USA', company_name: 'Acme', ...fields } as unknown as ScrapedJob)

describe('salary scoring model (2026-12-15)', () => {
  it('flat is 2 points per $1k with no ceiling; curved stays the default', () => {
    expect(salaryScoreForModel(50_000, 'flat')).toBeCloseTo(1)
    expect(salaryScoreForModel(100_000, 'flat')).toBeCloseTo(2)
    expect(salaryScoreForModel(0, 'flat')).toBe(0)
    expect(salaryScoreForModel(100_000)).toBeCloseTo(0.8)
    expect(salaryModelOf('flat')).toBe('flat')
    expect(salaryModelOf('anything')).toBe('curved')
  })
  it('a search under the flat model puts the flat score on the job', () => {
    const wrappers = [{ job: job({ salary_min: 100_000, salary_max: 100_000, salary_period: 'year', salary_currency: 'USD', salary_source: 'posted' }), scores: {} as { salary?: number }, totalScore: 0 }]
    addSalaryToTotals(wrappers, 1, 'flat')
    expect(wrappers[0].scores.salary).toBeCloseTo(2)
  })
})

describe('salary score (2026-10-15)', () => {
  it('runs straight to 80 at $100k, then curves toward 100', () => {
    expect(salaryScoreFromAnnualUsd(0)).toBe(0)
    expect(salaryScoreFromAnnualUsd(50_000)).toBeCloseTo(0.4)
    expect(salaryScoreFromAnnualUsd(100_000)).toBeCloseTo(0.8)
    expect(salaryScoreFromAnnualUsd(200_000)).toBeGreaterThan(0.92)
    expect(salaryScoreFromAnnualUsd(200_000)).toBeLessThan(0.94)
    expect(salaryScoreFromAnnualUsd(10_000_000)).toBeLessThanOrEqual(1)
  })

  it('reads posted pay as US dollars a year, the middle of a range', () => {
    expect(postedAnnualUsd(job({ salary_min: 80_000, salary_max: 100_000, salary_period: 'year', salary_currency: 'USD' }))).toBeCloseTo(90_000)
    expect(postedAnnualUsd(job({ salary_min: 25, salary_period: 'hour', salary_currency: 'USD' }))).toBeCloseTo(52_000)
    expect(postedAnnualUsd(job({ salary_min: 25, salary_period: 'hour' }))).toBeNull()
  })

  it('scores posted pay first and scores again when the pay changes', () => {
    const posted = job({ salary_min: 50_000, salary_max: 50_000, salary_period: 'year', salary_currency: 'USD' })
    const first = jobSalaryScore(posted)
    expect(first).toMatchObject({ estimated: false })
    expect(first?.score).toBeCloseTo(0.4)
    posted.salary_min = 100_000
    posted.salary_max = 100_000
    expect(jobSalaryScore(posted)?.score).toBeCloseTo(0.8)
  })

  it('keeps a job inside a band only when its pay is known and within it', () => {
    const band = salaryBandOf({ minUsd: 60_000, maxUsd: 120_000 })!
    expect(inSalaryBand({ score: 0.6, annualUsd: 75_000, estimated: false }, band)).toBe(true)
    expect(inSalaryBand({ score: 0.4, annualUsd: 50_000, estimated: true }, band)).toBe(false)
    expect(inSalaryBand(null, band)).toBe(false)
    expect(salaryBandOf({})).toBeNull()
  })

  it("scores an employer from the mean of its posted pay", () => {
    const jobs = [60_000, 100_000].map((pay) => job({ salary_min: pay, salary_max: pay, salary_period: 'year', salary_currency: 'USD' }))
    expect(employerSalaryScore(jobs)).toMatchObject({ annualUsd: 80_000, estimated: false, jobs: 2 })
  })
})


describe('salary in the ranking total (2026-10-16)', () => {
  const pay = (usd: number) => job({ salary_min: usd, salary_max: usd, salary_period: 'year', salary_currency: 'USD' })

  it('adds weight times the salary score to each total', () => {
    const wrappers = [{ job: pay(100_000), scores: {}, totalScore: 1 }, { job: pay(50_000), scores: {}, totalScore: 1 }]
    addSalaryToTotals(wrappers, 2)
    expect(wrappers[0].totalScore).toBeCloseTo(1 + 0.8 * 2)
    expect(wrappers[1].totalScore).toBeCloseTo(1 + 0.4 * 2)
  })

  it('counts a job whose pay is not known at the median, never as zero', () => {
    const unknown = job({ name: '', location: '' })
    const wrappers = [
      { job: pay(100_000), scores: {}, totalScore: 0 },
      { job: pay(50_000), scores: {}, totalScore: 0 },
      { job: pay(75_000), scores: {}, totalScore: 0 },
      { job: unknown, scores: {} as { salary?: number }, totalScore: 0 },
    ]
    addSalaryToTotals(wrappers, 1)
    expect(wrappers[3].scores.salary).toBeUndefined()
    expect(wrappers[3].totalScore).toBeCloseTo(salaryScoreFromAnnualUsd(75_000))
  })

  it('gives the returned page its salary scores without touching the totals', () => {
    const page = [{ job: pay(100_000), scores: {} as { salary?: number }, totalScore: 3 }]
    withSalaryScores(page)
    expect(page[0].scores.salary).toBeCloseTo(0.8)
    expect(page[0].totalScore).toBe(3)
  })
})

describe('posted pay as the ranking reads it (2026-10-17)', () => {
  it('scores a forint monthly salary from the posting, not an estimate', () => {
    const job = { name: 'Junior Product Owner', salary_min: 825000, salary_max: 1000000, salary_currency: 'HUF', salary_period: 'month', salary_source: 'posted' } as never
    const score = jobSalaryScore(job)
    expect(score?.estimated).toBe(false)
    expect(score?.annualUsd).toBeGreaterThan(25_000)
    expect(score?.annualUsd).toBeLessThan(35_000)
  })
  it('marks a source estimate (Adzuna) as estimated, at its own figure', () => {
    const score = jobSalaryScore({ name: 'HR Business Partner', salary_min: 47423, salary_max: 47423, salary_currency: 'GBP', salary_period: 'year', salary_source: 'estimated', salary_is_estimated: true } as never)
    expect(score?.estimated).toBe(true)
    expect(Math.round(score!.annualUsd)).toBe(Math.round(47423 * 1.27))
  })
  it('reads small US figures with no period as hourly', () => {
    expect(postedAnnualUsd({ salary_min: 22, salary_max: 28, salary_currency: 'USD' } as never)).toBe(25 * 2080)
  })
  it('drops a yearly figure over a million dollars as a misread', () => {
    expect(postedAnnualUsd({ salary_min: 1000000, salary_max: 1000000, salary_currency: 'EUR', salary_period: 'year' } as never)).toBeNull()
  })
})

describe("an estimate follows the employer's pay level once it's known (2026-10-17)", () => {
  it('is worked out again when the level arrives, not kept from before', () => {
    const job = { name: 'Registered Nurse', location: 'Boston, MA', company_name: 'Level Test Hospital' } as ScrapedJob
    const before = jobSalaryScore(job)
    if (!before) return   // no estimator data in this checkout: nothing to compare
    setEmployerLevelForTesting('Level Test Hospital', 1.5, 12)
    const after = jobSalaryScore(job)
    expect(after?.annualUsd).toBeGreaterThan(before.annualUsd)
    // A copy of the same job gets the same figure (the memo is keyed by the level too).
    expect(jobSalaryScore({ ...job })?.annualUsd).toBe(after?.annualUsd)
  })
})
