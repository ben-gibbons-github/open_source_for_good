import { describe, expect, it } from 'vitest'
import { presentSourceDates } from './SourceDates.js'

const TODAY = new Date('2026-11-23T00:00:00Z')

describe('presentSourceDates (the dates a citation popover shows)', () => {
  it('shows the page text date beside an older search date (Indeed: search 2014-12-19, page says Updated October 17, 2026)', () => {
    const s = presentSourceDates({ domain: 'indeed.com', url: 'https://www.indeed.com/cmp/X/reviews', title: 'Working at X | Indeed', date: '2014-12-19', excerpt: '5 Reviews Updated October 17, 2026 ## Overall rating' }, TODAY)
    expect(s.date).toBe('2014-12-19')
    expect(s.textDate).toBe('2026-10-17')
  })
  it('adds no text date when it is the same month as the search date', () => {
    const s = presentSourceDates({ domain: 'x.com', url: 'https://x.com/a', title: 'A', date: '2026-10-02', excerpt: 'Posted October 17, 2026' }, TODAY)
    expect(s.textDate).toBeUndefined()
  })
  it('drops a date every page of a site shares (ProPublica Nonprofit Explorer 2013-05-09, Revelio refresh day) and keeps a text date', () => {
    expect(presentSourceDates({ domain: 'projects.propublica.org', url: 'https://projects.propublica.org/nonprofits/organizations/1', date: '2013-05-09', title: 'T', excerpt: '' }, TODAY).date).toBe('')
    expect(presentSourceDates({ domain: 'reveliolabs.com', url: 'https://reveliolabs.com/x', date: '2026-08-31', title: 'T', excerpt: '' }, TODAY).date).toBe('')
    expect(presentSourceDates({ domain: 'kroll.com', url: 'https://www.kroll.com/a', date: '2001-01-01', title: 'T', excerpt: '' }, TODAY).date).toBe('')
    expect(presentSourceDates({ domain: 'www.propublica.org', url: 'https://www.propublica.org/article/x', date: '2013-05-09', title: 'T', excerpt: '' }, TODAY).date).toBe('2013-05-09')
  })
  it('marks a YYYY-01-01 search date as year-only', () => {
    expect(presentSourceDates({ domain: 'x.com', url: 'https://x.com/a', date: '2023-01-01', title: 'T', excerpt: '' }, TODAY).dateYearOnly).toBe(true)
    expect(presentSourceDates({ domain: 'x.com', url: 'https://x.com/a', date: '2023-03-01', title: 'T', excerpt: '' }, TODAY).dateYearOnly).toBeUndefined()
  })
  it('turns a date the pipeline read from the page (datedFromText) into the text date and leaves no search date', () => {
    const s = presentSourceDates({ domain: 'x.com', url: 'https://x.com/a', date: '2024-05-03', datedFromText: true, title: 'T', excerpt: '' }, TODAY)
    expect(s.date).toBe('')
    expect(s.textDate).toBe('2024-05-03')
  })
})
