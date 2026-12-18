import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { deriveEmployerLocation } from './EmployerLocation.js'

function makeJob(overrides: Partial<ScrapedJob> = {}): ScrapedJob {
  return {
    name: 'Test role',
    company_name: 'Test employer',
    location: 'Unknown',
    remote: 'No',
    location_lon: Number.NaN,
    location_lat: Number.NaN,
    description: '',
    type: 'Full-time',
    source: 'Test',
    source_url: 'https://example.com/job',
    posted: '2026-09-22',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
    ...overrides,
  }
}

describe('deriveEmployerLocation', () => {
  it('lists unique valid job locations while using the first coordinates for scoring', () => {
    const result = deriveEmployerLocation([
      makeJob(),
      makeJob({ location: 'Toronto, Ontario', location_lat: 43.6532, location_lon: -79.3832 }),
      makeJob({ location: 'Vancouver, BC', location_lat: 49.2827, location_lon: -123.1207 }),
      makeJob({ location: 'toronto, ontario', location_lat: 43.6532, location_lon: -79.3832 }),
    ], 'Montreal, Quebec')

    expect(result).toEqual({
      label: 'Toronto, Ontario, Vancouver, BC',
      lat: 43.6532,
      lon: -79.3832,
      isFallback: false,
    })
  })

  it('folds a location into a longer location that contains it', () => {
    const result = deriveEmployerLocation([
      makeJob({ location: 'Salt Lake City, UT', location_lat: 40.7608, location_lon: -111.891 }),
      makeJob({ location: 'Salt Lake City, UT, US', location_lat: 40.7608, location_lon: -111.891 }),
    ], '')

    expect(result.label).toBe('Salt Lake City, UT, US')
  })

  it('uses the AI fallback when no job has a valid location', () => {
    const result = deriveEmployerLocation([
      makeJob({ location_lat: 45.5019, location_lon: -73.5674 }),
    ], 'Montreal, Quebec')

    expect(result).toEqual({
      label: 'Montreal, Quebec',
      lat: 45.5019,
      lon: -73.5674,
      isFallback: true,
    })
  })
})
