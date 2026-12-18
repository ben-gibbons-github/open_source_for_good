// Salaries for Jooble jobs saved before the scrapers read Jooble's `salary` field (2026-10-03): each stored Jooble job
// with no salary takes the one its API response gave, from the scrapers' HTTP cache, read as the scrapers now read it
// (postedSalaryFromText). Jobs Jooble still lists get theirs when its rotating searches see them again; this fills the
// ones the cache already holds. The owner's catch (2026-10-05): "jobs scraped from jooble don't carry their salaries".
//
//   npx tsx src/scraping/aggregators/joobleSalaryBackfillCli.ts [--dry-run]
import { DatabaseSync } from 'node:sqlite'
import { gunzipSync } from 'node:zlib'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { postedSalaryFromText } from '../core/PortalIngestionUtils.js'

const moduleDir = path.dirname(fileURLToPath(import.meta.url))
const DB_FILE = process.env.SCRAPED_JOBS_DB ?? path.join(moduleDir, '..', '..', '..', 'cache', 'scraped_jobs.sqlite')
const SOURCES = ['Jooble', 'JoobleV2']
const dryRun = process.argv.includes('--dry-run')

const db = new DatabaseSync(DB_FILE)
db.exec('PRAGMA busy_timeout = 30000')

// Each job link's salary text and location, from every cached Jooble response (the latest wins).
const salaries = new Map<string, { salary: string; location: string }>()
for (const source of SOURCES) {
  const rows = db.prepare('SELECT body_text, body_gzip FROM scraper_http_cache WHERE source = ? ORDER BY cached_at_ms').all(source) as
    Array<{ body_text: string | null; body_gzip: Uint8Array | null }>
  for (const row of rows) {
    let data: { jobs?: Array<{ link?: string; salary?: string; location?: string }> }
    try {
      data = JSON.parse(row.body_gzip ? gunzipSync(row.body_gzip).toString('utf8') : row.body_text ?? '')
    } catch {
      continue
    }
    for (const job of data.jobs ?? []) {
      const link = String(job.link ?? '').trim()
      const salary = String(job.salary ?? '').trim()
      if (link && salary) salaries.set(`url:${link}`, { salary, location: String(job.location ?? '') })
    }
  }
}

const missing = db.prepare(`SELECT component_name, job_key, payload_json FROM scraped_jobs
  WHERE component_name IN (${SOURCES.map(() => '?').join(', ')}) AND json_extract(payload_json, '$.salary_min') IS NULL`).all(...SOURCES) as
  Array<{ component_name: string; job_key: string; payload_json: string }>
const update = db.prepare('UPDATE scraped_jobs SET payload_json = ? WHERE component_name = ? AND job_key = ?')
let filled = 0
let unreadable = 0
db.exec('BEGIN')
for (const row of missing) {
  const found = salaries.get(row.job_key)
  if (!found) continue
  const parsed = postedSalaryFromText(found.salary, found.location)
  if (parsed.salaryMin === undefined) {
    unreadable += 1
    continue
  }
  const job = JSON.parse(row.payload_json)
  Object.assign(job, { salary_min: parsed.salaryMin, salary_max: parsed.salaryMax, salary_currency: parsed.salaryCurrency,
    salary_period: parsed.salaryPeriod, salary_source: 'posted' })
  if (!dryRun) update.run(JSON.stringify(job), row.component_name, row.job_key)
  filled += 1
}
db.exec(dryRun ? 'ROLLBACK' : 'COMMIT')
console.log(`${salaries.size} cached Jooble links with salary text; ${missing.length} stored Jooble jobs without a salary; ` +
  `${dryRun ? 'would fill' : 'filled'} ${filled}${unreadable ? ` (${unreadable} more stated pay the parser can't read)` : ''}.`)
