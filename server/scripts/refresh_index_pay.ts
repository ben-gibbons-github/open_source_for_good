// Refreshes the search-index pay columns of the jobs of the employers the salary scan flagged: a job whose stored posting carries a salary (posted, plausible) but whose index row has none
// (the pay was enriched after the row was indexed). The pay is derived exactly as the indexer does (src/salary/IndexedPay.ts indexedPayOf: the minimum-wage drop included).
//   npx tsx scripts/refresh_index_pay.ts            (employers from python/lean/salary_scan.sqlite table salary_missing where the below-minimum rule does not drop the job)
import { DatabaseSync } from 'node:sqlite'
import path from 'node:path'
import { indexedPayOf } from '../src/salary/IndexedPay.js'
import type { ScrapedJob } from '../src/scraping/core/ScrapedJob.js'

const root = path.resolve(process.cwd(), '..')
const scan = new DatabaseSync(path.join(root, 'python', 'lean', 'salary_scan.sqlite'), { readOnly: true })
const idx = new DatabaseSync(path.join(root, 'server', 'cache', 'search_index.sqlite'))
idx.exec('PRAGMA busy_timeout=120000')
const jobs = new DatabaseSync(path.join(root, 'server', 'cache', 'scraped_jobs.sqlite'), { readOnly: true })
jobs.exec('PRAGMA busy_timeout=120000')
const keys = (scan.prepare('SELECT DISTINCT key FROM salary_missing WHERE COALESCE(implausible, 0) = 0').all() as Array<{ key: string }>).map((r) => r.key)
const rows = idx.prepare('SELECT j.rid, j.job_key, c.name FROM jobs j JOIN components c ON c.id = j.component_id WHERE j.employer_key = ? AND j.pay_min IS NULL AND j.pay_max IS NULL')
const pick = jobs.prepare('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?')
const set = idx.prepare('UPDATE jobs SET pay_min = ?, pay_max = ?, pay_currency = ?, pay_period = ?, pay_source = ? WHERE rid = ?')
let checked = 0
let fixed = 0
for (const key of keys) {
  for (const r of rows.all(key) as Array<{ rid: number; job_key: string; name: string }>) {
    checked += 1
    const p = pick.get(r.name, r.job_key) as { payload_json: string } | undefined
    if (!p) continue
    let pay
    try { pay = indexedPayOf(JSON.parse(p.payload_json) as ScrapedJob) } catch { continue }
    if (pay.payMin === null && pay.payMax === null) continue
    set.run(pay.payMin, pay.payMax, pay.payCurrency, pay.payPeriod, pay.paySource, r.rid)
    fixed += 1
  }
}
console.log(`refresh_index_pay: ${keys.length} employers, ${checked} jobs without index pay checked, ${fixed} given their posted pay`)
