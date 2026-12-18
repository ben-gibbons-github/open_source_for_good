import { describe, expect, it } from 'vitest'
import { buildWorkdayUrl, workdayApiTenant, workdayDetailSample, workdayDetailUrl } from './WorkdayAPI.js'

describe('Workday jobs API addresses', () => {
  it('keeps hyphens in the host but uses underscores in the API path', () => {
    expect(workdayApiTenant('sallie-mae')).toBe('sallie_mae')
    const { url } = buildWorkdayUrl({ tenant: 'sallie-mae', wdN: 'wd5', site: 'SallieMae', name: 'Sallie Mae' } as never, 0)
    expect(url).toBe('https://sallie-mae.wd5.myworkdayjobs.com/wday/cxs/sallie_mae/SallieMae/jobs')
    expect(buildWorkdayUrl({ tenant: 'walmart', wdN: 'wd5', site: 'WalmartExternal' } as never, 20).url)
      .toBe('https://walmart.wd5.myworkdayjobs.com/wday/cxs/walmart/WalmartExternal/jobs')
  })
})

describe('Workday job details for a sample of a board', () => {
  const board = { tenant: 'sallie-mae', wdN: 'wd5', site: 'SallieMae', name: 'Sallie Mae' } as never

  it('reads a job\'s JSON on the jobs API\'s path', () => {
    expect(workdayDetailUrl(board, 'https://sallie-mae.wd5.myworkdayjobs.com/SallieMae/job/Newark-DE/Analyst_R123'))
      .toBe('https://sallie-mae.wd5.myworkdayjobs.com/wday/cxs/sallie_mae/SallieMae/job/Newark-DE/Analyst_R123')
    expect(workdayDetailUrl(board, 'https://sallie-mae.wd5.myworkdayjobs.com/SallieMae')).toBeNull()
  })

  it('samples the same jobs every run, whatever order the list gives', () => {
    const jobs = Array.from({ length: 50 }, (_, index) => ({ sourceUrl: `https://x.wd5.myworkdayjobs.com/S/job/A/J_R${index}` }))
    const sample = workdayDetailSample(jobs, 10)
    expect(sample).toHaveLength(10)
    expect(workdayDetailSample([...jobs].reverse(), 10)).toEqual(sample)
    // A job that closes leaves the rest of the sample in place.
    const without = jobs.filter((job) => job !== sample[3])
    expect(workdayDetailSample(without, 10).slice(0, 9)).toEqual(sample.filter((job) => job !== sample[3]))
    expect(workdayDetailSample(jobs, 0)).toEqual([])
  })
})
