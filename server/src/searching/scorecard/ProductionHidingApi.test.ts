/**
 * Check 26 (guardrails.md, Batch 3; the owner, 2026-10-25): the production API never returns a hidden employer or its jobs. Runs the
 * live site's code paths (NODE_ENV=production) on a temp database: the discovery search (SearchMain), an employer's own jobs
 * (SearchCompanyJobs) and a direct job link (the job:get socket). An employer with serious red flags (RedFlagHiding.ts) must
 * stay out of all three; an employer without any must show, so the test can't pass by hiding everything.
 */
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import type { Socket } from 'socket.io'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { registerJobGetSocketOn } from '../../server/iomodule/ioOnJobGet.js'
import SearchMain from '../searchMain/SearchMain.js'
import SearchCompanyJobs from '../searchEmployers/SearchCompanyJobs.js'
import { clearEmployerScorecard, saveEmployerScorecard, type EmployerScorecard } from './EmployerScorecardStore.js'
import { getCacheDb } from '../../database/connection.js'
import { forgetRedFlags, isRedFlagHidden } from './RedFlagHiding.js'

const HIDDEN = 'Hidden Harbor Co'
const OPEN = 'Open Harbor Co'
const HIDDEN_URL = 'https://jobs.example.test/hidden-harbor/1'
const OPEN_URL = 'https://jobs.example.test/open-harbor/1'

function makeJob(company: string, url: string): ScrapedJob {
  return {
    name: `Dock Technician at ${company}`,
    company_name: company,
    location: 'Remote',
    remote: 'Remote',
    location_lon: 0,
    location_lat: 0,
    description: 'Maintains the harbor cranes and the loading docks.',
    type: 'Full-time',
    source: 'Test',
    source_url: url,
    posted: '2026-10-20',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
  } as unknown as ScrapedJob
}

// Serious worker-protection findings and a severe enforcement matter: a red flag that hides the employer on the live site (not sized).
const hiddenCard = {
  promptVersion: '8.0', scorecardVersion: 'v11', answers: { audit: { worker_protection: 'serious', regulatory_enforcement: 'severe' } },
  sources: [], scores: { audit: 80, impact: 80, qualityOfLife: 80, overall: 80 }, savedAtMs: Date.parse('2026-10-20T00:00:00Z'),
} as unknown as EmployerScorecard
const openCard = {
  promptVersion: '8.0', scorecardVersion: 'v11', answers: { audit: { worker_protection: 'strong' } },
  sources: [], scores: { audit: 80, impact: 80, qualityOfLife: 80, overall: 80 }, savedAtMs: Date.parse('2026-10-20T00:00:00Z'),
} as unknown as EmployerScorecard

const jobs = [makeJob(HIDDEN, HIDDEN_URL), makeJob(OPEN, OPEN_URL)]
const payload = { query: '', resumeText: '', locationText: '', start: 0, end: 100 }
const env = process.env.NODE_ENV

describe('the production API never shows a hidden employer or its jobs (check 26)', () => {
  // Saved and cleared as a dev server would (production saves check the legal double check and stop the process otherwise).
  beforeAll(() => {
    // A saved scorecard updates its employer's row (the scraper's record), so the rows are made first.
    const insert = getCacheDb().prepare(`INSERT OR REPLACE INTO scraped_employer_cache (employer_key, name, ai_summary, ai_red_flag_summary, ai_score,
      ai_red_flag_score, ai_impact_summary, ai_impact_score, employee_qol_score, employee_qol_summary, updated_at_ms)
      VALUES (?, ?, '', '', 0, 0, '', 0, 0, '', ?)`)
    for (const name of [HIDDEN, OPEN]) insert.run(name.toLowerCase(), name, Date.now())
    clearEmployerScorecard(HIDDEN.toLowerCase())
    clearEmployerScorecard(OPEN.toLowerCase())
    saveEmployerScorecard(HIDDEN.toLowerCase(), hiddenCard)
    saveEmployerScorecard(OPEN.toLowerCase(), openCard)
    forgetRedFlags()
    process.env.NODE_ENV = 'production'
  })

  afterAll(() => {
    process.env.NODE_ENV = env
    clearEmployerScorecard(HIDDEN.toLowerCase())
    clearEmployerScorecard(OPEN.toLowerCase())
    getCacheDb().prepare('DELETE FROM scraped_employer_cache WHERE employer_key IN (?, ?)').run(HIDDEN.toLowerCase(), OPEN.toLowerCase())
    forgetRedFlags()
  })

  it('hides the red-flagged employer and not the other one (the setup means something)', () => {
    expect(isRedFlagHidden(HIDDEN)).toBe(true)
    expect(isRedFlagHidden(OPEN)).toBe(false)
  })

  it('leaves the hidden employer and its jobs out of discovery search', async () => {
    const result = await new SearchMain().search(jobs, payload)
    const urls = result.matched.map((wrapper) => wrapper.job.source_url)
    expect(urls).toContain(OPEN_URL)
    expect(urls).not.toContain(HIDDEN_URL)
    expect(result.matched.some((wrapper) => wrapper.job.company_name === HIDDEN)).toBe(false)
  })

  it('answers an employer page for the hidden employer with nothing', async () => {
    const hidden = await new SearchCompanyJobs().search(jobs, { companyName: HIDDEN } as never)
    expect(hidden.matched).toEqual([])
    expect(hidden.employer).toBeNull()
    expect(hidden.totalBeforeQuery).toBe(0)

    const open = await new SearchCompanyJobs().search(jobs, { companyName: OPEN } as never)
    expect(open.matched.map((wrapper) => wrapper.job.source_url)).toEqual([OPEN_URL])
  })

  it('finds no job by a direct link to a hidden employer\'s job', async () => {
    const handlers: Record<string, (...args: unknown[]) => unknown> = {}
    const socket = { id: 'check-26-socket', on: (event: string, handler: (...args: unknown[]) => unknown) => { handlers[event] = handler } }
    registerJobGetSocketOn({ socket: socket as unknown as Socket, getJobs: () => jobs } as never)
    const reply = (url: string) => new Promise<{ result: unknown; error?: string }>((resolve) => {
      void handlers['job:get']({ sourceUrl: url, resumeText: '', locationText: '' }, resolve)
    })
    const hidden = await reply(HIDDEN_URL)
    expect(hidden.result).toBeNull()
    expect(hidden.error).toBe('Job not found')
    const open = await reply(OPEN_URL)
    expect(open.result).not.toBeNull()
  })
})
