import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import {
  JOB_NAME_WEIGHT,
  findSegmentToken,
  getJobTokenRecord,
  jobSegmentOffset,
  recordHasSearchToken,
  segmentCount,
  segmentDocLength,
  segmentFrequency,
  titleSegmentOffset,
} from './JobTokenRecord.js'
import { lookupToken } from './TokenRepository.js'

const job = (overrides: Partial<ScrapedJob>): ScrapedJob => ({
  name: 'Data Analyst',
  company_name: 'Northwind Traders',
  location: 'Berlin',
  remote: 'Unknown',
  location_lon: 0,
  location_lat: 0,
  description: 'Analyst role: build dashboards and reports',
  type: 'Full-time',
  source: 'Greenhouse',
  source_url: 'https://example.com/job-token-record',
  posted: '2026-09-01',
  impact_number: 0,
  audit_number: 0,
  audit_text: '',
  tags: ['analytics'],
  ...overrides,
})

describe('JobTokenRecord', () => {
  it('packs search tokens from name, company, description, source and tags', () => {
    const record = getJobTokenRecord(job({}))
    for (const word of ['data', 'analyst', 'northwind', 'dashboards', 'greenhouse', 'analytics']) {
      expect(recordHasSearchToken(record, lookupToken(word))).toBe(true)
    }
    expect(recordHasSearchToken(record, lookupToken('zzznotaword'))).toBe(false)
    expect(recordHasSearchToken(record, -1)).toBe(false)
  })

  it('weights title words in the job segment and keeps a separate title segment', () => {
    const record = getJobTokenRecord(job({}))
    const jobOffset = jobSegmentOffset(record)
    const titleOffset = titleSegmentOffset(record)
    const analyst = lookupToken('analyst')

    // "analyst" appears once in the title (weight 10) and once in the description (weight 1).
    expect(segmentFrequency(record, jobOffset, findSegmentToken(record, jobOffset, analyst))).toBe(JOB_NAME_WEIGHT + 1)
    expect(segmentCount(record, titleOffset)).toBe(2)
    expect(segmentDocLength(record, titleOffset)).toBe(2)
    expect(findSegmentToken(record, titleOffset, lookupToken('dashboards'))).toBe(-1)
  })

  it('builds the record once per job object', () => {
    const shared = job({ source_url: 'https://example.com/job-token-record-once' })
    expect(getJobTokenRecord(shared)).toBe(getJobTokenRecord(shared))
  })
})
