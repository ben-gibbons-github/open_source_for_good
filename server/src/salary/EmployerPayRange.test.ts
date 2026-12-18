import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { employerPayRange } from './EmployerPayRange.js'

function job(fields: Partial<ScrapedJob>): ScrapedJob {
  return {
    name: 'Registered Nurse', company_name: 'Test Health', location: 'Portland, OR', remote: 'No', location_lon: 0, location_lat: 0,
    description: '', type: 'Full-time', source: 'Test', source_url: 'https://example.com/1', posted: '2026-09-30',
    impact_number: 0, audit_number: 0, audit_text: '', tags: [], ...fields,
  } as ScrapedJob
}

describe('employer pay ranges', () => {
  it('spans the posted pay of its jobs, in the period most of them use', () => {
    const range = employerPayRange([
      job({ salary_min: 20, salary_max: 25, salary_currency: 'USD', salary_period: 'hour' }),
      job({ salary_min: 22, salary_max: 30, salary_currency: 'USD', salary_period: 'hour' }),
      job({ salary_min: 62_400, salary_max: 72_800, salary_currency: 'USD', salary_period: 'year' }),
    ])
    expect(range).toEqual({ min: 20, max: 35, currency: 'USD', period: 'hour', estimated: false, jobs: 3 })
  })

  it('says when some of the range is estimated, and leaves out jobs in other currencies', () => {
    const range = employerPayRange([
      job({ salary_min: 40, salary_max: 50, salary_currency: 'USD', salary_period: 'hour' }),
      job({ name: 'Registered Nurse' }),
      job({ salary_min: 30, salary_max: 35, salary_currency: 'EUR', salary_period: 'hour' }),
    ])
    expect(range?.currency).toBe('USD')
    expect(range?.estimated).toBe(true)
    expect(range?.jobs).toBe(2)
  })

  it("doesn't let one outlier set the top once there are enough jobs", () => {
    const jobs = Array.from({ length: 30 }, (_, i) => job({ salary_min: 50_000 + i * 100, salary_max: 60_000 + i * 100, salary_currency: 'USD', salary_period: 'year' }))
    jobs.push(job({ salary_min: 400_000, salary_max: 500_000, salary_currency: 'USD', salary_period: 'year' }))
    const range = employerPayRange(jobs)!
    expect(range.period).toBe('year')
    expect(range.max).toBeLessThan(70_000)
  })

  it('is null when no job gives or can estimate pay', () => {
    expect(employerPayRange([job({ name: 'Zzzq Qqq', location: 'Berlin, Germany' })])).toBeNull()
  })
})
