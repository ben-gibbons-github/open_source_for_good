import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../../../scraping/core/ScrapedJob.js'
import { buildFilteringContext } from './buildContext.js'
import { isEligibleJob } from './predicates.js'
import type { SearchPayload } from './types.js'

function job(company_name: string, source = 'Greenhouse'): ScrapedJob {
  return {
    name: 'Nurse', company_name, location: 'Boston, MA', remote: '', description: 'Care for patients.', type: 'Full-time',
    source, source_url: `https://example.com/${encodeURIComponent(company_name)}`, posted: '2026-10-01', tags: [],
  } as unknown as ScrapedJob
}

function context(searchPayload: SearchPayload) {
  return buildFilteringContext({
    jobs: [], searchPayload, rawQuery: '', queryTerms: [], logFlags: {} as never, logSearchMain: false, hiddenExclusionsEnabled: true,
  })
}

describe('the staffing agency and job board filter', () => {
  // A hospital, an agency by its name's staffing word, a board on data/middlemen.txt, and a feed (shown as "Employer not named").
  const jobs = [job('Boston Children’s Hospital'), job('Acme Staffing Solutions'), job('Jobgether'), job('Dynamics ATS')]
  const kept = (searchPayload: SearchPayload) => jobs.filter((each) => isEligibleJob(each, context(searchPayload))).map((each) => each.company_name)

  it('keeps every job by default', () => {
    expect(kept({})).toHaveLength(4)
    expect(kept({ middlemen: 'include' })).toHaveLength(4)
  })

  it('leaves out the jobs shown under an agency or a board', () => {
    expect(kept({ middlemen: 'exclude' })).toEqual(['Boston Children’s Hospital', 'Dynamics ATS'])
  })

  it('keeps only those jobs when asked', () => {
    expect(kept({ middlemen: 'only' })).toEqual(['Acme Staffing Solutions', 'Jobgether'])
  })

  it('reads an unknown value as the default', () => {
    expect(kept({ middlemen: 'some' as never })).toHaveLength(4)
  })
})
