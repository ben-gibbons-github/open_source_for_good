import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { isHybridJob, isRemoteJob } from './remote.js'

const job = (fields: Partial<ScrapedJob>) => ({ name: 'Engineer', ...fields }) as ScrapedJob

describe('work arrangement: the job\'s own fields decide first (2026-10-18)', () => {
  it('keeps a job marked remote remote when its description mentions hybrid', () => {
    const remote = job({ remote: 'Remote', location: 'United States', description: 'Build our hybrid cloud platform.' })
    expect(isHybridJob(remote)).toBe(false)
    expect(isRemoteJob(remote)).toBe(true)
  })
  it('a hybrid field wins', () => {
    expect(isHybridJob(job({ remote: 'Hybrid', description: 'Remote-friendly team.' }))).toBe(true)
  })
  it('reads the description when the fields say nothing', () => {
    expect(isHybridJob(job({ location: 'Boston, MA', description: 'This is a hybrid role, three days in the office.' }))).toBe(true)
    expect(isRemoteJob(job({ location: 'Boston, MA', description: 'Fully remote role.' }))).toBe(true)
  })
})

describe('a description makes a job remote only when it clearly says so (2026-10-19)', () => {
  it('"Located Remotely? N" is not remote', () => {
    expect(isRemoteJob(job({ remote: 'Unknown', location: 'Sydney NSW', description: 'Schedule Full Time Located Remotely? N Position Type Non-Management' }))).toBe(false)
  })
  it('other uses of "remote" are not remote work, nor "hybrid cloud" hybrid work', () => {
    expect(isRemoteJob(job({ location: 'Boston, MA', description: 'Experience with remote patient monitoring.' }))).toBe(false)
    expect(isHybridJob(job({ location: 'Boston, MA', description: 'Build our hybrid cloud platform.' }))).toBe(false)
  })
})
