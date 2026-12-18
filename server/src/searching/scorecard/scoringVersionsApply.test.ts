// The apply-only runner's rename step (scoringVersionsApply.ts): the server's own rename pass on stored jobs while the dev
// server is down. Everything on a temp directory: its own jobs database, search index stand-in, rename file and pass records.
import { writeFileSync } from 'node:fs'
import path from 'node:path'
import { DatabaseSync } from 'node:sqlite'
import { describe, expect, it, vi } from 'vitest'

const tmp = vi.hoisted(() => {
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { mkdtempSync: mk } = require('node:fs') as typeof import('node:fs')
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { tmpdir } = require('node:os') as typeof import('node:os')
  // eslint-disable-next-line @typescript-eslint/no-require-imports
  const { join } = require('node:path') as typeof import('node:path')
  const dir = mk(join(tmpdir(), 'jsfg-renames-'))
  process.env.EMPLOYER_RENAMES_FILE = join(dir, 'employer-renames.txt')
  process.env.EMPLOYER_RENAMES_MARKER_DIR = join(dir, 'markers')
  // The jobs DB the rename pass reads and rewrites (ScrapedJobsDb.ts opens its own connection): a temp file.
  process.env.SCRAPED_JOBS_DB_FILE_FOR_TESTS = join(dir, 'scraped_jobs.sqlite')
  return { dir, indexed: [] as Array<{ component: string; names: string[] }> }
})

let jobsDb: DatabaseSync
let indexDb: DatabaseSync
vi.mock('../../database/connection.js', () => ({ getCacheDb: () => jobsDb, CACHE_DB_FILE: ':memory:' }))
vi.mock('../../searchIndex/searchIndexPaths.js', () => ({ SEARCH_INDEX_FILE: `${tmp.dir}/index.sqlite` }))
vi.mock('../../searchIndex/searchIndexRuntime.js', () => ({
  getSearchIndex: () => ({ store: { db: indexDb, componentIdOf: (name: string) => (name === 'Workable' ? 1 : undefined) } }),
  indexSavedJobs: async (component: string, jobs: Array<{ company_name: string }>) => { tmp.indexed.push({ component, names: jobs.map((job) => job.company_name) }) },
}))

const { applyPass } = await import('./scoringVersionsApply.js')
const { renameStoredEmployerJobs } = await import('../../scraping/core/EmployerRenames.js')
const { buildScrapedJobKey } = await import('../../scraping/core/JobKey.js')

describe('scoring-versions apply: the rename pass', () => {
  it('renames stored jobs by data/employer-renames.txt (jobs DB and search index) before applying answers, once per file version', async () => {
    writeFileSync(path.join(tmp.dir, 'index.sqlite'), '')
    writeFileSync(process.env.EMPLOYER_RENAMES_FILE as string, 'Workable|Target|Target Group   # not Target Corporation\n')
    jobsDb = new DatabaseSync(process.env.SCRAPED_JOBS_DB_FILE_FOR_TESTS as string)
    jobsDb.exec(`CREATE TABLE scraped_jobs (component_name TEXT NOT NULL, job_key TEXT NOT NULL, payload_json TEXT NOT NULL, updated_at_ms INTEGER NOT NULL,
                   last_seen_at_ms INTEGER, PRIMARY KEY (component_name, job_key));
                 CREATE TABLE scraped_employer_cache (employer_key TEXT PRIMARY KEY, ai_prompt TEXT)`)
    indexDb = new DatabaseSync(':memory:')
    indexDb.exec('CREATE TABLE jobs (job_key TEXT, component_id INTEGER, employer_key TEXT)')
    const jobs = [
      { name: 'Analyst', company_name: 'Target', source: 'Workable', source_url: 'https://apply.workable.com/j/A1' },
      { name: 'Clerk', company_name: 'Target', source: 'Workable', source_url: 'https://apply.workable.com/j/A2' },
      { name: 'Driver', company_name: 'Acme', source: 'Workable', source_url: 'https://apply.workable.com/j/A3' },
    ]
    for (const job of jobs) {
      const key = buildScrapedJobKey(job as never)
      jobsDb.prepare('INSERT INTO scraped_jobs VALUES (?, ?, ?, 1, 5)').run('Workable', key, JSON.stringify(job))
      indexDb.prepare('INSERT INTO jobs VALUES (?, 1, ?)').run(key, job.company_name.toLowerCase())
    }
    const order: string[] = []
    const result = await applyPass({
      renameStoredEmployerJobs: async () => { order.push('renames'); return renameStoredEmployerJobs() },
      applyAiBatchAnswers: () => { order.push('answers'); return { applied: 0, failed: 0 } },
      rescoreStoredScorecards: async () => { order.push('rescore'); return 0 },
      stampAnswerVersions: () => { order.push('stamp') },
    })
    expect(result.renamed).toBe(2)
    expect(order).toEqual(['renames', 'answers', 'rescore', 'stamp'])
    const names = (jobsDb.prepare('SELECT payload_json FROM scraped_jobs ORDER BY job_key').all() as Array<{ payload_json: string }>)
      .map((row) => (JSON.parse(row.payload_json) as { company_name: string }).company_name)
    expect(names).toEqual(['Target Group', 'Target Group', 'Acme'])
    expect(tmp.indexed).toEqual([{ component: 'Workable', names: ['Target Group', 'Target Group'] }])
    // The same file again: nothing to do (the server's marker), as at its next 5-minute pass.
    expect((await applyPass({ renameStoredEmployerJobs, applyAiBatchAnswers: () => ({ applied: 0, failed: 0 }),
      rescoreStoredScorecards: async () => 0, stampAnswerVersions: () => undefined })).renamed).toBe(0)
  })
})
