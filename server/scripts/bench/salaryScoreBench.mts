// Benchmark of the salary score added to the search (2026-10-15): the per-job cost when salary has weight, cold and cached,
// for jobs with posted pay and jobs that need an estimate.   npx tsx scripts/bench/salaryScoreBench.mts
import { estimateBudget, jobSalaryScore, salaryScoreFromAnnualUsd } from '../../src/salary/SalaryScore.js'
import { warmSalaryEstimates } from '../../src/salary/SalaryEstimates.js'
import type { ScrapedJob } from '../../src/scraping/core/ScrapedJob.js'

const N = 50_000
const titles = ['Registered Nurse', 'Software Engineer', 'Teacher', 'Data Analyst', 'Warehouse Associate', 'Social Worker', 'Accountant', 'Electrician']
const places = ['Seattle, WA, USA', 'Boston, MA, USA', 'Austin, TX, USA', 'London, UK', 'Berlin, Germany']
const posted: ScrapedJob[] = Array.from({ length: N }, (_, i) => ({ name: titles[i % 8], location: places[i % 5], company_name: `Co ${i % 900}`,
  salary_min: 40_000 + (i % 97) * 1000, salary_max: 60_000 + (i % 89) * 1500, salary_period: 'year', salary_currency: 'USD' } as unknown as ScrapedJob))
const unposted: ScrapedJob[] = Array.from({ length: N }, (_, i) => ({ name: `${titles[i % 8]}${i % 7 ? '' : ' II'}`, location: places[i % 5], company_name: `Co ${i % 900}` } as unknown as ScrapedJob))

function time(label: string, fn: () => void) {
  const t = performance.now(); fn(); const ms = performance.now() - t
  console.log(`${label}: ${ms.toFixed(1)} ms (${(ms * 1000 / N).toFixed(2)} µs a job)`)
}
let sink = 0
time('curve only', () => { for (let i = 0; i < N; i++) sink += salaryScoreFromAnnualUsd(30_000 + i * 5) })
time('posted pay, cold', () => { for (const job of posted) sink += jobSalaryScore(job)?.score ?? 0 })
time('posted pay, cached', () => { for (const job of posted) sink += jobSalaryScore(job)?.score ?? 0 })
const warm = performance.now(); warmSalaryEstimates(); console.log(`estimator load: ${(performance.now() - warm).toFixed(0)} ms (at startup already)`)
let left = 0
time('estimates, cold, 150 ms budget', () => { const b = estimateBudget(); for (const job of unposted) { const s = jobSalaryScore(job, b); if (!s) left++; sink += s?.score ?? 0 } })
console.log(`  left for a later search: ${left} of ${N}`)
time('estimates, second search', () => { const b = estimateBudget(); for (const job of unposted) sink += jobSalaryScore(job, b)?.score ?? 0 })
posted[0].salary_min = 250_000; posted[0].salary_max = 300_000
console.log('changed pay rescored:', jobSalaryScore(posted[0])?.score.toFixed(3), sink > 0 ? '' : '!')
