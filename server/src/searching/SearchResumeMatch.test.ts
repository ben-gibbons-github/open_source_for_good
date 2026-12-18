import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { calculateResumeScore, setIndexedResumeScorer } from './SearchResumeMatch.js'

describe('SearchResumeMatch title weighting', () => {
  it('weights the job title 10x and penalizes missed titles strongly', () => {
    const job: ScrapedJob = {
      name: 'Senior Software Engineer',
      company_name: 'Acme',
      location: 'Remote',
      remote: 'Remote',
      location_lon: 0,
      location_lat: 0,
      description: 'We build backend services and hire experienced engineers',
      type: 'Full-time',
      source: 'Test',
      source_url: 'https://example.com/job-title-weighting',
      posted: '2026-08-01',
      impact_number: 0,
      audit_number: 0,
      audit_text: '',
      tags: [],
    }

    const exactTitleScore = calculateResumeScore(job, 'senior software engineer backend services experienced engineers')
    const missingTitleScore = calculateResumeScore(job, 'backend services experienced engineers')

    expect(exactTitleScore).toBeGreaterThan(0.9)
    expect(missingTitleScore).toBeLessThan(0.25)
    expect(exactTitleScore).toBeGreaterThan((missingTitleScore ?? 0) * 3)
  })
})

describe('a résumé without a-z letters (2026-10-18)', () => {
  it("goes to the index's scorer, and two such résumés don't share cached scores", () => {
    const job = { name: 'Payroll Specialist', company_name: 'Acme', location: 'Remote', remote: 'Remote', location_lon: 0, location_lat: 0,
      description: 'Payroll', type: 'Full-time', source: 'Test', source_url: 'https://example.com/tokenless', posted: '2026-08-01',
      impact_number: 0, audit_number: 0, audit_text: '', tags: [] } as ScrapedJob
    setIndexedResumeScorer((_job, text) => (text.includes('Ｐａｙｒｏｌｌ') ? 0.7 : 0.2))
    try {
      expect(calculateResumeScore(job, 'Ｐａｙｒｏｌｌ　Ｓｐｅｃｉａｌｉｓｔ')).toBe(0.7)
      expect(calculateResumeScore(job, '給与計算担当者')).toBe(0.2)
      expect(calculateResumeScore(job, '   ')).toBe(0)
    } finally {
      setIndexedResumeScorer(null)
    }
  })
})
