import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { getSalaryEstimator, normalizeTitle, seniority, titleCandidates, usState } from './SalaryEstimator.js'
import { employerFactor, salaryEstimateFor } from './SalaryEstimates.js'

// Real test jobs with what python/salary_estimate.py estimates for them (python/export_salary_data.py writes it).
const fixture = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'salary_parity.json'), 'utf8')) as {
  cases: Array<{ title: string; location: string; meta: unknown; expected: Record<string, any> }>
  worldCases?: Array<{ title: string; country: string; meta: unknown; tags?: string[]; expected: Record<string, any> }>
}

describe('SalaryEstimator', () => {
  it('normalises titles, reads states and seniority as the Python estimator does', () => {
    expect(normalizeTitle('Sr. Software Engineer II (Remote)')).toBe('software engineer')
    expect(titleCandidates('Abilene - Live-In Direct Support / Caregiver-up to $43,')).toEqual(['abilene live in direct support caregiver', 'abilene', 'live in direct support', 'caregiver'])
    expect(usState('Framingham, MA')).toEqual(['MA', true])
    expect(usState('US - New York')).toEqual(['NY', true])
    expect(usState('Washington, DC')).toEqual(['DC', true])
    expect(usState('United Kingdom')).toEqual([null, false])
    expect(seniority('Lead Teacher - Toddler Room')).toBe('lead')
    expect(seniority('Anything', [['seniority', 'manager']])).toBe('manager')
  })

  it('estimates real jobs as the Python estimator does', () => {
    const estimator = getSalaryEstimator()
    expect(estimator).not.toBeNull()
    let same = 0
    const different: string[] = []
    for (const testCase of fixture.cases) {
      const got = estimator!.estimate({ title: testCase.title, location: testCase.location, meta: testCase.meta })
      const want = testCase.expected
      const hourMid = want.hour_mid === null || Number.isNaN(want.hour_mid) ? undefined : want.hour_mid
      const matches = got.soc === want.soc && got.how === want.how && got.state === want.state && got.us === want.us
        && got.level === want.level && (got.area ?? null) === (want.area ?? null) && Math.abs(got.score - want.score) < 1e-9
        && (hourMid === undefined ? got.hourMid === undefined : Math.abs((got.hourMid ?? 0) - hourMid) < 1e-6)
      if (matches) same += 1
      else different.push(`${testCase.title} | ${testCase.location}: got ${got.soc}/${got.score.toFixed(4)}/${got.state}/${got.level}/${got.hourMid}, want ${want.soc}/${Number(want.score).toFixed(4)}/${want.state}/${want.level}/${want.hour_mid}`)
    }
    // Only exact similarity ties may break differently (Python keeps the first in its sparse row's order).
    expect(different, different.join('\n')).toHaveLength(0)
    expect(same).toBe(fixture.cases.length)
  })

  it('estimates jobs outside the US as python/world_wages.py does', () => {
    const estimator = getSalaryEstimator()!
    const cases = fixture.worldCases ?? []
    expect(cases.length).toBeGreaterThan(50)
    const different: string[] = []
    for (const testCase of cases) {
      const got = estimator.estimateWorld({ title: testCase.title, meta: testCase.meta, tags: testCase.tags }, testCase.country)
      const want = testCase.expected
      const ok = want.year_mid === null || want.year_mid === undefined || Number.isNaN(want.year_mid)
        ? got === null
        : got !== null && got.soc === want.soc && got.how === want.how && got.country === want.country && got.figure === want.figure
          && got.currency === want.currency && got.level === want.level && Math.abs(got.yearMid - want.year_mid) <= 1e-6 * want.year_mid
      if (!ok) different.push(`${testCase.title} | ${testCase.country}: got ${JSON.stringify(got && { soc: got.soc, how: got.how, mid: got.yearMid })}, want ${want.soc}/${want.how}/${want.year_mid}`)
    }
    expect(different, different.join('\n')).toHaveLength(0)
  }, 30_000)   // ESCO's matchers for each country's languages take a few seconds to build

  it('estimates pay for US jobs without posted pay, never over posted pay', () => {
    const job = { name: 'Registered Nurse', location: 'Portland, OR', company_name: 'Test Clinic', type: 'Full-time' } as never
    const estimate = salaryEstimateFor(job)
    expect(estimate).toMatchObject({ version: '2', currency: 'USD', period: 'year', area: 'OR', occupation: 'Registered Nurses' })
    expect(estimate!.min).toBeLessThan(estimate!.mid)
    expect(estimate!.mid).toBeLessThan(estimate!.max)
    expect(estimate!.credit).toMatch(/Bureau of Labor Statistics/)
    expect(salaryEstimateFor({ ...(job as object), salary_min: 90000 } as never)).toBeNull()
    // Outside the US: the country's figures, in its currency (python/world_wages.py).
    expect(salaryEstimateFor({ name: 'Registered Nurse', location: 'London, United Kingdom' } as never))
      .toMatchObject({ currency: 'GBP', area: 'United Kingdom', occupation: 'Registered Nurses', credit: expect.stringMatching(/International Labour Organization/) })
    const cashier = salaryEstimateFor({ name: 'Cashier', location: 'Austin, TX', company_name: 'Test Store' } as never)
    expect(cashier?.period).toBe('hour')
  })

  it('scales by the employer’s own pay level, pulled toward 1 when few jobs post pay', () => {
    expect(employerFactor([])).toBe(1)
    expect(employerFactor([1.3])).toBeCloseTo(1 + 0.3 / 3, 6)
    expect(employerFactor([1.2, 1.4, 1.3, 1.25, 1.35, 1.3])).toBeCloseTo(1 + 0.3 * 6 / 8, 6)
    expect(employerFactor([5, 5, 5, 5, 5, 5, 5, 5])).toBe(1.8)
  })
})

describe('estimates never come back empty (2026-11-25: a title and a country are enough)', () => {
  const cases: Array<[string, string, Record<string, unknown>]> = [
    // The country has figures but the title matches no occupation well: the country's all-employee figure at the job's level.
    ['Sponsor Donor Care Specialist', 'Thailand', { currency: 'THB' }],
    // The country has no figures (Kosovo, Kazakhstan, Malawi, Gabon, Maldives): the median of its region's countries, in dollars.
    ['Cook', 'Pristina, Kosovo', { currency: 'USD', figure: 'region', area: 'Kosovo' }],
    ['Education Client Advisor', 'Almaty, Kazakhstan', { currency: 'USD', figure: 'region' }],
    ['Executive Chef', 'Maldives', { currency: 'USD', figure: 'region' }],
    // A US title that matches no occupation: all employees' mean earnings.
    ['Xyzzy Plugh', 'Boston, MA', { currency: 'USD', area: 'US', occupation: 'All occupations' }],
    // No country at all: every country with figures.
    ['Engineer', '', { currency: 'USD', figure: 'region', area: 'Worldwide' }],
  ]
  for (const [name, location, want] of cases) {
    it(`${name} | ${location || '(no location)'}`, () => {
      const estimate = salaryEstimateFor({ name, location } as never)
      expect(estimate).toMatchObject(want)
      expect(estimate!.mid).toBeGreaterThan(0)
      expect(estimate!.min).toBeLessThanOrEqual(estimate!.mid)
      expect(estimate!.max).toBeGreaterThanOrEqual(estimate!.mid)
    })
  }
})
