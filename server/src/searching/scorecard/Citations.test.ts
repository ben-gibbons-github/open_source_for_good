import { describe, expect, it } from 'vitest'
import { asOfLabel, passageFor, searchPhrased, searchesFor, withCitationContext, withPassages } from './Citations.js'
import { evidenceSources, excerptOf, withExcerpts } from './CompanyScorecard.js'

// The citations drawer (the owner's call, 2026-10-05): a short excerpt of each cited search result with its link, the
// search behind it and the research's day; the tray's wording dated.
const PROMPT = `## Role Details
- Company: Acme Widgets

## Research evidence
### Employee reviews and workplace
[1] indeed.com, 2026-03-01: Acme Widgets reviews — Employees rate Acme Widgets 4.2 out of 5 across 1,200 reviews. ${'Pay and benefits are praised. '.repeat(20)} <https://www.indeed.com/cmp/acme/reviews>
### Public records (government and nonprofit data)
[2] sec.gov: SEC annual reports (XBRL figures): Acme Widgets reported net income of $12M. <https://www.sec.gov/acme>
`

describe('citations', () => {
  it('saves each source with its section and an excerpt of at most 500 characters, cut at a word', () => {
    const sources = withExcerpts(evidenceSources(PROMPT), PROMPT)
    expect(sources[0]).toMatchObject({ n: 1, domain: 'indeed.com', section: 'Employee reviews and workplace' })
    expect(sources[0].excerpt!.startsWith('Employees rate Acme Widgets 4.2 out of 5')).toBe(true)
    expect(sources[0].excerpt!.length).toBeLessThanOrEqual(501)
    expect(sources[0].excerpt!.endsWith('…')).toBe(true)
    expect(sources[1]).toMatchObject({ section: 'Public records (government and nonprofit data)' })
    expect(excerptOf('short text')).toBe('short text')
  })

  it('serves each cited source with the search behind it and the day the research ran, and dates the wording', () => {
    const served = withCitationContext({
      options: [{ name: 'No legal matters found in web search', sources: [{ n: 1, title: 't', domain: 'indeed.com', url: 'https://x', section: 'Employee reviews and workplace' }] }],
      records: [{ n: 2, title: 't', domain: 'sec.gov', url: 'https://y', section: 'Public records (government and nonprofit data)' }],
    }, 'Acme Widgets', '2026-10-05')
    expect(served.options[0].name).toBe('No legal matters found in search as of Oct 5, 2026')
    expect(served.options[0].sources[0]).toMatchObject({ retrieved: '2026-10-05', search: expect.arrayContaining(['Acme Widgets employee reviews ratings']) })
    expect((served.records[0] as { search?: string[] }).search?.[0]).toMatch(/^Public records under its name/)
    // No day: the wording stays as it is, and nothing is invented.
    const undated = withCitationContext({ name: 'No legal matters found in web search' }, 'Acme', undefined)
    expect(undated.name).toBe('No legal matters found in search')
  })

  it('fills only the name into a search and leaves out what it can no longer know', () => {
    expect(searchesFor('What the employer is', 'Acme')).toEqual(['Acme', 'Acme about', 'Acme'])
    expect(searchesFor(undefined, 'Acme')).toBeUndefined()
    expect(asOfLabel('2026-01-09')).toBe('Jan 9, 2026')
  })
})


describe('the passage behind each answer', () => {
  const GLASSDOOR = 'Add a review Is this your company? About Reviews Pay and benefits Jobs Interviews ClickHouse Reviews 3.6 52% would recommend ' +
    'to a friend (24 total reviews) 77% positive business outlook Ratings by category 4.3 Compensation and benefits 4.0 Career opportunities ' +
    '3.7 Diversity and inclusion 3.6 Culture and values 3.1 Work/Life balance'

  it("finds the answered number beside its label's words, not the page's opening", () => {
    const pay = passageFor(GLASSDOOR, { numbers: ['4.3'], strong: 'Pay & Benefits Rating compensation' }, 80)!
    expect(pay).toContain('4.3 Compensation and benefits')
    expect(pay.startsWith('Add a review')).toBe(false)
    // 3.6 twice: the overall rating sits by "Reviews"; culture's by "Culture".
    expect(passageFor(GLASSDOOR, { numbers: ['3.6'], strong: 'Review Rating reviews' }, 60)).toContain('Reviews 3.6')
  })

  it("finds the level's words where they gather, and nothing when they don't", () => {
    const text = 'Founded in 1990, Acme makes widgets. ' + 'It sells worldwide. '.repeat(10) + 'In 2024 OSHA fined Acme $250,000 in penalties for safety violations at its plant.'
    expect(passageFor(text, { strong: 'penalties or settlements with a regulator of $100,000 or more', weak: 'Government enforcement against it: OSHA safety regulators' }))
      .toContain('OSHA fined Acme $250,000 in penalties')
    expect(passageFor('Acme sells widgets around the world.', { strong: 'penalties regulator settlements' })).toBeUndefined()
  })

  it("prefers the checker's quote, then the matched passage, by question and evidence number", () => {
    const tray = { audit: { rows: [{ key: 'regulatory_enforcement', kind: 'choice', options: [{ value: 'significant', sources: [{ n: 4, title: '', domain: 'osha.gov', url: 'https://o' }, { n: 5, title: '', domain: 'x.com', url: 'https://x' }] }] }] } }
    const marked = withPassages(tray, { 'audit.regulatory_enforcement': { 5: 'matched text' } }, new Map([['audit.regulatory_enforcement', new Map([[4, 'quoted text']])]]))
    expect(marked.audit.rows[0].options[0].sources).toMatchObject([{ passage: 'quoted text', passageKind: 'checked' }, { passage: 'matched text', passageKind: 'matched' }])
  })
})

describe('the tray says "found in search" (2026-10-18)', () => {
  it('rewrites web search, search results and evidence to "found in search"', () => {
    expect(searchPhrased('No legal matters found in web search')).toBe('No legal matters found in search')
    expect(searchPhrased('Ratings of 4.5 or more found in search results')).toBe('Ratings of 4.5 or more found in search')
    expect(searchPhrased('Nothing in the evidence.')).toBe('Nothing in the search results.')
    expect(searchPhrased('Not found in the evidence')).toBe('Not found in search')
    expect(searchPhrased('No evidence item shows how it is owned')).toBe('No source found in search shows how it is owned')
    expect(searchPhrased('found in its job ads or web search')).toBe('found in its job ads or search')
    expect(searchPhrased('the evidence counts 10,000 or more')).toBe('sources found in search count 10,000 or more')
  })
})
