import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { dropImplausiblePay } from './MinimumWage.js'

// A job's pay as the search index keeps it (2026-10-17, the owner: "salary is still very buggy. I see (est) on scores
// where the salary comes from the job, 1000k a month scored as 80%, and then marked as 'unknown'"). The search ranks light
// jobs built from index rows (indexedJobs.lightJobFromRow), which had no pay: every salary score in a search was the
// title's estimate, while the tile showed the posting's own pay. The index now keeps the posting's pay fields (as stored,
// after the save-time enrichment and the minimum-wage check the browser's copy gets), so the ranking, the tile and the
// job tray read the same pay.

export interface IndexedPay {
  payMin: number | null
  payMax: number | null
  payCurrency: string | null
  payPeriod: string | null
  paySource: string | null
}

const NO_PAY: IndexedPay = { payMin: null, payMax: null, payCurrency: null, payPeriod: null, paySource: null }

function positive(value: unknown): number | null {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : null
}

/** The pay fields a job's index row keeps: as the browser's copy shows them (no figure far below the minimum wage). */
export function indexedPayOf(job: Pick<ScrapedJob, 'salary_min' | 'salary_max' | 'salary_currency' | 'salary_period' | 'salary_source' | 'location' | 'name'>): IndexedPay {
  const payMin = positive(job.salary_min)
  const payMax = positive(job.salary_max)
  if (payMin === null && payMax === null) return NO_PAY
  const copy = { ...job } as ScrapedJob
  dropImplausiblePay([copy])
  if (positive(copy.salary_min) === null && positive(copy.salary_max) === null) return NO_PAY
  return {
    payMin: positive(copy.salary_min),
    payMax: positive(copy.salary_max),
    payCurrency: copy.salary_currency ? String(copy.salary_currency) : null,
    payPeriod: copy.salary_period ? String(copy.salary_period) : null,
    paySource: copy.salary_source ? String(copy.salary_source) : null,
  }
}

/** A light job's pay from its index row (the columns are null when the posting gave none or the row predates them). */
export function applyIndexedPay(job: ScrapedJob, row: { pay_min?: number | null; pay_max?: number | null; pay_currency?: string | null; pay_period?: string | null; pay_source?: string | null }): void {
  if (!(Number(row.pay_min) > 0) && !(Number(row.pay_max) > 0)) return
  if (Number(row.pay_min) > 0) job.salary_min = Number(row.pay_min)
  if (Number(row.pay_max) > 0) job.salary_max = Number(row.pay_max)
  if (row.pay_currency) job.salary_currency = row.pay_currency
  if (row.pay_period) job.salary_period = row.pay_period
  if (row.pay_source) job.salary_source = row.pay_source as ScrapedJob['salary_source']
}
