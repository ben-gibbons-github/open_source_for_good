import { DatabaseSync } from 'node:sqlite'
import { describe, expect, it } from 'vitest'
import type { ScrapedJob } from '../core/ScrapedJob.js'
import { buildScrapedJobKey } from '../core/JobKey.js'
import { writeSaveChunk } from './ScrapedJobsDb.js'

// A database of its own (in memory), never the live one.
function database(): DatabaseSync {
  const db = new DatabaseSync(':memory:')
  db.exec(`CREATE TABLE scraped_jobs (component_name TEXT NOT NULL, job_key TEXT NOT NULL, payload_json TEXT NOT NULL,
             updated_at_ms INTEGER NOT NULL, last_seen_at_ms INTEGER, PRIMARY KEY(component_name, job_key));
           CREATE TABLE component_cache_state (component_name TEXT PRIMARY KEY, updated_at_ms INTEGER NOT NULL);`)
  return db
}
const job = (id: number, description = 'Clean and restock the ward.') =>
  ({ name: `Porter ${id}`, company_name: 'Acme Hospital', location: 'Leeds', description, source: 'Test', source_url: `https://example.org/jobs/${id}` }) as ScrapedJob
const row = (db: DatabaseSync, saved: ScrapedJob) =>
  db.prepare('SELECT payload_json, last_seen_at_ms FROM scraped_jobs WHERE component_name = ? AND job_key = ?').get('Test', buildScrapedJobKey(saved)) as
    { payload_json: string; last_seen_at_ms: number }
const HOUR = 60 * 60 * 1000
const seen = { seenInScrape: true, markFresh: false }

describe('a save chunk (ScrapedJobsDb.writeSaveChunk)', () => {
  it('inserts new jobs', async () => {
    const db = database()
    const result = await writeSaveChunk(db, 'Test', [job(1), job(2)], 1_000, seen)
    expect(result).toMatchObject({ existing: 0, inserted: 2, touched: 0, unchanged: 0 })
    expect(result.savedJobs).toHaveLength(2)
    expect(row(db, job(1)).last_seen_at_ms).toBe(1_000)
  })

  it("leaves an unchanged job seen within 6 hours as it is, and still passes it on to the index", async () => {
    const db = database()
    await writeSaveChunk(db, 'Test', [job(1)], 1_000, seen)
    const result = await writeSaveChunk(db, 'Test', [job(1)], 1_000 + 5 * HOUR, seen)
    expect(result).toMatchObject({ existing: 1, inserted: 0, touched: 0, unchanged: 1 })
    expect(result.savedJobs).toHaveLength(1)
    expect(row(db, job(1)).last_seen_at_ms).toBe(1_000)
  })

  it('rewrites a changed job at once, and an unchanged one once its last sighting is 6 hours old', async () => {
    const db = database()
    await writeSaveChunk(db, 'Test', [job(1), job(2)], 1_000, seen)
    const changed = job(1, 'Clean and restock the ward. Nights.')
    const soon = await writeSaveChunk(db, 'Test', [changed, job(2)], 1_000 + HOUR, seen)
    expect(soon).toMatchObject({ touched: 1, unchanged: 1 })
    expect(JSON.parse(row(db, job(1)).payload_json).description).toBe(changed.description)
    expect(row(db, job(1)).last_seen_at_ms).toBe(1_000 + HOUR)
    const later = await writeSaveChunk(db, 'Test', [changed, job(2)], 1_000 + 6 * HOUR, seen)
    expect(later).toMatchObject({ touched: 1, unchanged: 1 })
    expect(row(db, job(2)).last_seen_at_ms).toBe(1_000 + 6 * HOUR)
  })

  it("leaves existing rows alone when the jobs didn't come from a live scrape, and marks the component fresh only when asked", async () => {
    const db = database()
    await writeSaveChunk(db, 'Test', [job(1)], 1_000, seen)
    const result = await writeSaveChunk(db, 'Test', [job(1, 'Changed.'), job(3)], 2_000, { seenInScrape: false, markFresh: false })
    expect(result).toMatchObject({ existing: 1, inserted: 1, touched: 0, unchanged: 0 })
    expect(result.savedJobs.map((saved) => saved.name)).toEqual(['Porter 3'])
    expect(JSON.parse(row(db, job(1)).payload_json).description).toBe(job(1).description)
    expect(db.prepare('SELECT COUNT(*) AS count FROM component_cache_state').get()).toEqual({ count: 0 })
    await writeSaveChunk(db, 'Test', [], 3_000, { seenInScrape: true, markFresh: true })
    expect(db.prepare('SELECT updated_at_ms FROM component_cache_state WHERE component_name = ?').get('Test')).toEqual({ updated_at_ms: 3_000 })
  })
})
