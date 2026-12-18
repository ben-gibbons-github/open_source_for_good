// Marks the jobs the salary scan flagged ("the source posting has a salary but the website shows none") whose posted pay the owner's below-minimum-pay rule
// drops on purpose (src/salary/MinimumWage.ts implausiblePay; the owner, 2026-10-08, and 2026-11-25 popup: "skip the below-minimum drops" in the scan).
// Reads python/lean/salary_scan.sqlite table salary_missing (key, cn, jk, implausible) and sets implausible = 1 where implausiblePay(payload) is not null, 0 otherwise.
// Run by python/lean/salary_scan.py (settle) from server/: npx tsx scripts/implausible_pay.ts
import { DatabaseSync } from 'node:sqlite'
import path from 'node:path'
import { implausiblePay } from '../src/salary/MinimumWage.js'
import type { ScrapedJob } from '../src/scraping/core/ScrapedJob.js'

const root = path.resolve(process.cwd(), '..')
const scan = new DatabaseSync(path.join(root, 'python', 'lean', 'salary_scan.sqlite'))
scan.exec('PRAGMA busy_timeout=120000')
const jobs = new DatabaseSync(path.join(root, 'server', 'cache', 'scraped_jobs.sqlite'), { readOnly: true })
jobs.exec('PRAGMA busy_timeout=120000')
const rows = scan.prepare('SELECT key, cn, jk FROM salary_missing WHERE implausible IS NULL').all() as Array<{ key: string; cn: string; jk: string }>
const pick = jobs.prepare('SELECT payload_json FROM scraped_jobs WHERE component_name = ? AND job_key = ?')
const set = scan.prepare('UPDATE salary_missing SET implausible = ? WHERE key = ? AND cn = ? AND jk = ?')
let dropped = 0
for (const r of rows) {
  const p = pick.get(r.cn, r.jk) as { payload_json: string } | undefined
  let flag = 0
  try {
    if (p) flag = implausiblePay(JSON.parse(p.payload_json) as ScrapedJob) ? 1 : 0
  } catch { flag = 0 }
  dropped += flag
  set.run(flag, r.key, r.cn, r.jk)
}
console.log(`implausible_pay: ${rows.length} flagged jobs checked, ${dropped} dropped by the below-minimum rule`)
