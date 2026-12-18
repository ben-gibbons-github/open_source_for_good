import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { isSalaryEstimatesEnabled, salaryEstimateFor } from './SalaryEstimates.js'

// The pay range an employer's jobs offer, for its tiles: posted pay where a job gives it, else the job's estimate
// (SalaryEstimates.ts), in the currency and period most of its jobs use. Worked out for the page of employers sent,
// from a sample of each one's jobs, and kept an hour.

export interface EmployerPayRange {
  min: number
  max: number
  currency: string
  period: 'hour' | 'year'
  /** Some of the pay in the range is estimated (the tile says "(est)"). */
  estimated: boolean
  /** How many jobs it's drawn from. */
  jobs: number
}

const HOURS: Record<string, number> = { hour: 1, day: 8, week: 40, month: 2080 / 12, year: 2080 }
export const PAY_RANGE_SAMPLE = 120
// A page of employers samples fewer of each one's jobs: an estimate costs about a millisecond the first time a title
// is seen, and twenty employers at 120 jobs held a page up for two seconds.
export const PAGE_PAY_RANGE_SAMPLE = 30
// With this many jobs, the ends are the 5th and 95th percentiles: one executive posting shouldn't set the top.
const TRIM_FROM = 20
const CACHE_MS = 60 * 60 * 1000
const CACHE_LIMIT = 5000
const cache = new Map<string, { range: EmployerPayRange | null; atMs: number }>()

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : undefined
}

interface Pay { low: number; high: number; currency: string; hourly: boolean; estimated: boolean }

function payOf(job: ScrapedJob, estimates: boolean): Pay | null {
  const low = positive(job.salary_min)
  const high = positive(job.salary_max)
  const hours = HOURS[String(job.salary_period ?? '')]
  if ((low || high) && hours && job.salary_currency) {
    return { low: (low ?? high!) / hours, high: (high ?? low!) / hours, currency: String(job.salary_currency), hourly: hours === 1, estimated: false }
  }
  if (!estimates || low || high) return null
  const estimate = salaryEstimateFor(job)
  if (!estimate) return null
  const scale = estimate.period === 'hour' ? 1 : HOURS.year
  return { low: estimate.min / scale, high: estimate.max / scale, currency: estimate.currency, hourly: estimate.period === 'hour', estimated: true }
}

function quantile(sorted: number[], q: number): number {
  const at = (sorted.length - 1) * q
  const below = Math.floor(at)
  return sorted[below] + (sorted[Math.min(sorted.length - 1, below + 1)] - sorted[below]) * (at - below)
}

/** An employer's pay range from its jobs (null when none gives or estimates pay). */
export function employerPayRange(jobs: readonly ScrapedJob[]): EmployerPayRange | null {
  const estimates = isSalaryEstimatesEnabled()
  const pays = jobs.slice(0, PAY_RANGE_SAMPLE).map((job) => payOf(job, estimates)).filter((pay): pay is Pay => pay !== null)
  if (pays.length === 0) return null
  const currencies = new Map<string, number>()
  for (const pay of pays) currencies.set(pay.currency, (currencies.get(pay.currency) ?? 0) + 1)
  const currency = [...currencies.entries()].sort((a, b) => b[1] - a[1])[0][0]
  const used = pays.filter((pay) => pay.currency === currency)
  const period: 'hour' | 'year' = used.filter((pay) => pay.hourly).length * 2 >= used.length ? 'hour' : 'year'
  const lows = used.map((pay) => pay.low).sort((a, b) => a - b)
  const highs = used.map((pay) => pay.high).sort((a, b) => a - b)
  const trim = used.length >= TRIM_FROM
  const scale = period === 'hour' ? 1 : HOURS.year
  const round = (value: number) => (period === 'hour' ? Math.round(value * 2) / 2 : Math.round(value / 1000) * 1000)
  const min = round((trim ? quantile(lows, 0.05) : lows[0]) * scale)
  const max = round((trim ? quantile(highs, 0.95) : highs[highs.length - 1]) * scale)
  return { min, max: Math.max(min, max), currency, period, estimated: used.some((pay) => pay.estimated), jobs: used.length }
}

/** employerPayRange, kept an hour per employer; `jobs` gives its jobs (a sample) when it isn't cached. */
export async function cachedEmployerPayRange(employerName: string, jobs: () => Promise<readonly ScrapedJob[]> | readonly ScrapedJob[]): Promise<EmployerPayRange | null> {
  const key = employerName.trim().toLowerCase()
  const known = cache.get(key)
  if (known && Date.now() - known.atMs < CACHE_MS) return known.range
  let range: EmployerPayRange | null = null
  try {
    range = employerPayRange(await jobs())
  } catch (error) {
    console.warn(`[Salary] Pay range for "${employerName}" failed:`, error)
  }
  if (cache.size >= CACHE_LIMIT) cache.delete(cache.keys().next().value as string)
  cache.set(key, { range, atMs: Date.now() })
  return range
}

/** A sample of an employer's jobs from the search index (none when the index isn't serving). */
export async function sampleEmployerJobs(employerName: string, limit = PAGE_PAY_RANGE_SAMPLE): Promise<ScrapedJob[]> {
  const { indexedCompanyJobs } = await import('../searchIndex/indexServer.js')
  const { hydrateJobs } = await import('../searchIndex/indexedJobs.js')
  return hydrateJobs(indexedCompanyJobs(employerName.trim().toLowerCase(), limit))
}
