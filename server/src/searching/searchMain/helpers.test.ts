import { describe, expect, it } from 'vitest'
import { boundedSearchPayload, MAX_LOCATION_CHARS, MAX_QUERY_CHARS, MAX_RESUME_CHARS } from './helpers.js'

describe('what one search may ask of the server (2026-10-06 security audit)', () => {
  it('cuts the query, place and résumé to their limits', () => {
    const bounded = boundedSearchPayload({
      query: 'a '.repeat(500_000),
      locationText: 'x'.repeat(10_000),
      resumeText: 'r'.repeat(1_000_000),
    }, false)
    expect(bounded.query).toHaveLength(MAX_QUERY_CHARS)
    expect(bounded.locationText).toHaveLength(MAX_LOCATION_CHARS)
    expect(bounded.resumeText).toHaveLength(MAX_RESUME_CHARS)
  })

  it('leaves an ordinary search as it was', () => {
    const payload = { query: 'registered nurse', locationText: 'Leeds, UK', resumeText: 'Ten years on wards.', includeRemoteJobs: false }
    expect(boundedSearchPayload(payload, false)).toEqual({ ...payload, searchLogFlags: undefined })
  })

  it('takes log flags only on a debug server', () => {
    const payload = { query: 'cook', searchLogFlags: { searchMain: true, resume: true } }
    expect(boundedSearchPayload(payload, false).searchLogFlags).toBeUndefined()
    expect(boundedSearchPayload(payload, true).searchLogFlags).toEqual({ searchMain: true, resume: true })
  })
})
