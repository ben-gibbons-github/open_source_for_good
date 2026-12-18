import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../core/ScrapedJob.js'
import { isStubDescription, jobFilledFromPage, sameJobTitle, withPageDescription } from './ScrapedJobsDb.js'

const workdayJob = (description = 'JR-0109169') => ({
  name: 'Senior Engineering Program Manager', company_name: 'Adobe', description, source: 'Workday',
  source_url: 'https://adobe.wd5.myworkdayjobs.com/external_experienced/job/San-Jose/Senior-Engineering-Program-Manager_R171555',
}) as ScrapedJob
const page = '<p>About the Role</p><p>The Document Cloud organization is looking for an experienced Senior Program Manager to own the ' +
  'end-to-end delivery of the Scan app.</p><p>The pay range for this position is $150,000 -- $200,000 annually.</p>'

describe('descriptions from the job page (pageSignals/)', () => {
  it('knows a stub: an ID, an empty field, a line of tags', () => {
    expect(isStubDescription('JR-0109169')).toBe(true)
    expect(isStubDescription('')).toBe(true)
    expect(isStubDescription('<p>Full-time</p>')).toBe(true)
    expect(isStubDescription(page)).toBe(false)
  })

  it('knows the same posting under a slightly different title, and another posting', () => {
    expect(sameJobTitle('Senior RN - ICU', 'Senior RN, ICU (Nights)')).toBe(true)
    expect(sameJobTitle('Senior Engineering Program Manager', 'Senior Engineering Program Manager')).toBe(true)
    expect(sameJobTitle('Senior Engineering Program Manager', 'Forward Deployed Engineer')).toBe(false)
    expect(sameJobTitle('Cashier', '')).toBe(false)
  })

  it("fills a stub with the page's description, works its pay out again, and marks where it came from", () => {
    const filled = jobFilledFromPage(workdayJob(), page, 'Senior Engineering Program Manager')
    expect(filled?.description).toBe(page)
    expect(filled?.description_source).toBe('job page')
    expect(filled?.salary_min).toBe(150000)
  })

  it('leaves alone a job with a real description, a page whose posting is another job, and a page with only a stub', () => {
    expect(jobFilledFromPage(workdayJob(page), `${page}<p>More.</p>`, 'Senior Engineering Program Manager')).toBeNull()
    expect(jobFilledFromPage(workdayJob(), page, 'Forward Deployed Engineer')).toBeNull()
    expect(jobFilledFromPage(workdayJob(), '<p>Apply now</p>', 'Senior Engineering Program Manager')).toBeNull()
  })

  it('fills a teaser the list cut off too', () => {
    const teaser = workdayJob('About the Role. The Document Cloud organization is looking for an experienced Senior Program Manager to own the end-to-end...')
    expect(jobFilledFromPage(teaser, page, 'Senior Engineering Program Manager')?.description).toBe(page)
  })

  it("keeps the page's description when the list brings the stub again", () => {
    const stored = new Map([['Workday|' + 'key', page]])
    const kept = withPageDescription('Workday', workdayJob(), () => stored.get('Workday|key'))
    expect(kept.description).toBe(page)
    expect(kept.description_source).toBe('job page')
    const fresh = workdayJob(`${page}<p>Updated.</p>`)
    expect(withPageDescription('Workday', fresh, () => page)).toBe(fresh)
  })
})
