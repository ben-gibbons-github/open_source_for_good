import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { detectJobCountry } from '../searching/searchDistance/locationParts.js'
import { EXTRA_USD_PER_UNIT, peerGroups } from './RegionPeers.js'
import { dropImplausiblePay } from './MinimumWage.js'
import { USD_PER_UNIT } from '../scraping/core/SalaryText.js'
import { getSalaryEstimator, seniority, SALARY_DATA_CREDITS, TAIWAN_SALARY_CREDITS, worldSalaryCredits, type Estimator } from './SalaryEstimator.js'

// Estimated pay for the jobs a search returns, when the posting gives none (SalaryEstimator.ts: public wage data for
// the job's occupation, state and seniority, scaled by the employer's own pay level). Worked out as each page is served,
// never stored, and kept apart from posted pay (`salary_estimate`, not the salary fields): an estimate never passes for
// what an employer or another site said. SALARY_ESTIMATES_ENABLED=false in server/.env turns it off.
// Each estimate carries its version (python/salary_estimate.VERSION, exported with the data). The serving rules here
// (the employer pay level, hourly or yearly display) are part of it: change them, bump the version there, re-export.

export interface JobSalaryEstimate {
  /** Which version of the pay estimates made it (python/salary_estimate.VERSION: '1' from 2026-09-30). */
  version: string
  min: number
  max: number
  mid: number
  /** USD in the US; the country's currency elsewhere (python/world_wages.py, version '2'). */
  currency: string
  period: 'hour' | 'year'
  /** The BLS occupation it's based on, and where: a state's figures, national ones ('US'), or another country (ISO3). */
  occupation: string
  area: string
  /** Outside the US: which ILOSTAT figure (the occupation group's, its skill level's, all employees') and its year. */
  figure?: 'group' | 'skill' | 'total' | 'occupation' | 'region'
  figureYear?: number
  level: string
  /** The employer's pay level against the estimate, from its other posted jobs, when known. */
  employerFactor?: number
  employerJobs?: number
  credit: string
}

const HOURS_PER_YEAR = 2080
const MIN_WAGE = 7.25
// Occupations paying less than this a year are shown per hour, as their postings usually are.
const HOURLY_BELOW = 55_000
// An employer's pay level: from up to this many of its jobs, pulled toward 1 when few post pay (n / (n + SHRINK)),
// and kept within these bounds (a few odd postings shouldn't double an estimate).
const EMPLOYER_SAMPLE = 40
const EMPLOYER_READ_CHUNK = 10
const EMPLOYER_SHRINK = 2
const EMPLOYER_FACTOR_BOUNDS: [number, number] = [0.6, 1.8]
const EMPLOYER_TTL_MS = 24 * 60 * 60 * 1000
const PERIOD_HOURS: Record<string, number> = { hour: 1, day: 8, week: 40, month: HOURS_PER_YEAR / 12, year: HOURS_PER_YEAR }

export function isSalaryEstimatesEnabled(): boolean {
  return !/^(?:false|0|off|no)$/i.test(String(process.env.SALARY_ESTIMATES_ENABLED ?? '').trim())
}

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : undefined
}

function hasPay(job: ScrapedJob): boolean {
  if (positive(job.salary_min) === undefined && positive(job.salary_max) === undefined) return false
  // A posted figure far below the minimum wage is dropped from the browser copy and the index row (indexedPayOf), so it is no pay here either and the job gets an estimate (2026-12-01).
  const copy = { ...job } as ScrapedJob
  dropImplausiblePay([copy])
  return positive(copy.salary_min) !== undefined || positive(copy.salary_max) !== undefined
}

function employerKey(job: ScrapedJob): string {
  return String(job.scrapedEmployer?.name ?? job.company_name ?? '').trim().toLowerCase()
}

// ── Employer pay levels (worked out in the background, a day at a time) ─────────────────────────
const employerLevels = new Map<string, { factor: number; jobs: number; atMs: number }>()
const pending: string[] = []
const pendingSet = new Set<string>()
let working = false

/** Posted pay per hour against the estimate, for an employer's jobs that post US-dollar pay. */
export function employerPayRatios(jobs: readonly ScrapedJob[]): number[] {
  const estimator = getSalaryEstimator()
  if (!estimator) return []
  const ratios: number[] = []
  for (const job of jobs) {
    if (job.salary_currency !== 'USD' || !['posted', 'description'].includes(String(job.salary_source ?? '')) || !PERIOD_HOURS[String(job.salary_period)]) continue
    const low = positive(job.salary_min)
    const high = positive(job.salary_max)
    const mid = low && high ? (low + high) / 2 : (low ?? high)
    if (!mid) continue
    const hourly = mid / PERIOD_HOURS[String(job.salary_period)]
    const estimate = estimator.estimate({ title: String(job.name ?? ''), location: String(job.location ?? ''), meta: job.meta })
    if (hourly >= MIN_WAGE && estimate.hourMid) ratios.push(hourly / estimate.hourMid)
  }
  return ratios
}

/** An employer's pay level from its posted-pay ratios: the median, pulled toward 1 when there are few, within bounds. */
export function employerFactor(ratios: readonly number[]): number {
  if (ratios.length === 0) return 1
  const sorted = [...ratios].sort((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  const median = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2
  const factor = 1 + (median - 1) * ratios.length / (ratios.length + EMPLOYER_SHRINK)
  return Math.min(EMPLOYER_FACTOR_BOUNDS[1], Math.max(EMPLOYER_FACTOR_BOUNDS[0], factor))
}

async function workOnEmployerLevels(): Promise<void> {
  if (working) return
  working = true
  try {
    const { indexedCompanyJobs } = await import('../searchIndex/indexServer.js')
    const { hydrateJobs } = await import('../searchIndex/indexedJobs.js')
    while (pending.length > 0) {
      const key = pending.shift()!
      try {
        // Its stored postings 10 at a time, the event loop free between (2026-10-17, the server optimizer: 40 at once held
        // the server 0.3-1.8 s an employer, read from disk, over and over after each search). The same jobs in the same
        // order; the key stays pending meanwhile, so a search asking for it doesn't queue it twice.
        const light = indexedCompanyJobs(key, EMPLOYER_SAMPLE)
        const full: ScrapedJob[] = []
        for (let start = 0; start < light.length; start += EMPLOYER_READ_CHUNK) {
          if (start > 0) await new Promise<void>((resolve) => setImmediate(resolve))
          full.push(...hydrateJobs(light.slice(start, start + EMPLOYER_READ_CHUNK)))
        }
        const ratios = employerPayRatios(full)
        employerLevels.set(key, { factor: employerFactor(ratios), jobs: ratios.length, atMs: Date.now() })
      } catch (error) {
        console.warn(`[Salary] Employer pay level for "${key}" failed:`, error)
        employerLevels.set(key, { factor: 1, jobs: 0, atMs: Date.now() })
      }
      pendingSet.delete(key)
      // One employer at a time, out of the way of searches.
      await new Promise<void>((resolve) => setImmediate(resolve))
    }
  } finally {
    working = false
  }
}

/**
 * The employer pay level an estimate of this job would use, as cache keys need it (2026-10-17): its factor once worked
 * out, '' while it isn't (the estimate then uses 1). Never queues the work itself. An estimate cached before the level
 * was known used to stay cached until the cache emptied, so the same job's figure could differ before and after a restart.
 */
export function employerLevelStamp(job: ScrapedJob): string {
  const known = employerLevels.get(employerKey(job))
  return known && Date.now() - known.atMs < EMPLOYER_TTL_MS && known.jobs > 0 ? String(known.factor) : ''
}

/** For tests: an employer's pay level as if worked out. */
export function setEmployerLevelForTesting(name: string, factor: number, jobs: number): void {
  employerLevels.set(name.trim().toLowerCase(), { factor, jobs, atMs: Date.now() })
}

function employerLevel(key: string): { factor: number; jobs: number } | null {
  const known = employerLevels.get(key)
  if (known && Date.now() - known.atMs < EMPLOYER_TTL_MS) return known
  if (key && !pendingSet.has(key)) {
    pendingSet.add(key)
    pending.push(key)
    setImmediate(() => void workOnEmployerLevels())
  }
  return known ?? null
}

// ── Estimates ────────────────────────────────────────────────────────────────────────────────────
function round(value: number, period: 'hour' | 'year'): number {
  return period === 'hour' ? Math.round(value * 2) / 2 : Math.round(value / 1000) * 1000
}

/** Outside the US: the country's figures (SalaryEstimator.estimateWorld), shown as US estimates are (hourly or yearly). */
function worldEstimateFor(job: ScrapedJob, estimator: Estimator): JobSalaryEstimate | null {
  const country = detectJobCountry(job)
  const world = estimator.estimateWorld({ title: String(job.name ?? ''), meta: job.meta, tags: job.tags }, country)
    ?? estimator.estimateWorldGeneric({ title: String(job.name ?? ''), meta: job.meta }, country)
  if (!world || !(world.yearMid > 0)) return null
  const annualMedian = world.soc ? estimator.annualMedian(world.soc) : null
  const partTime = /part[\s-]*time|per diem|hourly/i.test(`${job.type ?? ''} ${job.name ?? ''}`)
  const period: 'hour' | 'year' = partTime || (annualMedian !== null && annualMedian < HOURLY_BELOW) ? 'hour' : 'year'
  const scale = period === 'hour' ? 1 / HOURS_PER_YEAR : 1
  return {
    version: estimator.worldVersion ?? estimator.version,
    min: round(world.yearLow * scale, period),
    max: round(world.yearHigh * scale, period),
    mid: round(world.yearMid * scale, period),
    currency: world.currency,
    period,
    occupation: world.occupation,
    // The country's name as people read it ("United Kingdom"); the figures are ILOSTAT's for world.country (ISO3).
    area: String(country ?? world.country).replace(/\b\p{L}/gu, (letter) => letter.toUpperCase()),
    level: world.level,
    figure: world.figure,
    figureYear: world.figureYear,
    credit: world.figure === 'occupation' ? TAIWAN_SALARY_CREDITS : worldSalaryCredits(world.country),
  }
}

const regionalCache = new Map<string, JobSalaryEstimate | null>()
const median = (values: number[]): number => { const sorted = [...values].sort((a, b) => a - b); const m = Math.floor(sorted.length / 2); return sorted.length % 2 ? sorted[m] : (sorted[m - 1] + sorted[m]) / 2 }

/**
 * A country with no figures of its own (Kosovo, Kazakhstan, Malawi...), or no country at all: the median of the estimates
 * for the same job in its neighbours (its UN subregion, else its continent, else every country with figures), in US dollars
 * at rough exchange rates. Never nothing: the last group is every country that has figures.
 */
function regionalEstimateFor(job: ScrapedJob, estimator: Estimator, country: string | null): JobSalaryEstimate | null {
  const title = String(job.name ?? '')
  const level = seniority(title, job.meta)
  const partTime = /part[\s-]*time|per diem|hourly/i.test(`${job.type ?? ''} ${job.name ?? ''}`)
  const cacheKey = `${country ?? ''}|${level}|${partTime ? 1 : 0}|${title}`
  if (regionalCache.has(cacheKey)) return regionalCache.get(cacheKey) ?? null
  const available = estimator.worldCountryNames()
  const availableIso = new Map(available.map((name) => [estimator.worldIso(name)!, name]))
  const groups = [...peerGroups(country), available]
  let result: JobSalaryEstimate | null = null
  for (const [groupIndex, group] of groups.entries()) {
    const last = groupIndex === groups.length - 1
    const peers = [...new Map(group.map((name) => estimator.worldIso(name)).filter((iso): iso is string => !!iso && availableIso.has(iso)).map((iso) => [iso, availableIso.get(iso)!])).values()].slice(0, last ? 40 : 12)
    const lows: number[] = [], mids: number[] = [], highs: number[] = [], used: string[] = []
    let soc = '', occupation = ''
    for (const peer of peers) {
      const w = estimator.estimateWorld({ title, meta: job.meta, tags: job.tags }, peer) ?? estimator.estimateWorldGeneric({ title, meta: job.meta }, peer)
      const rate = w ? USD_PER_UNIT[w.currency] ?? EXTRA_USD_PER_UNIT[w.currency] : undefined
      if (!w || !rate || !(w.yearMid > 0)) continue
      lows.push(w.yearLow * rate); mids.push(w.yearMid * rate); highs.push(w.yearHigh * rate); used.push(peer)
      soc ||= w.soc
      occupation ||= w.occupation
    }
    if (mids.length < (last ? 1 : 2)) continue
    const annualMedian = soc ? estimator.annualMedian(soc) : null
    const period: 'hour' | 'year' = partTime || (annualMedian !== null && annualMedian < HOURLY_BELOW) ? 'hour' : 'year'
    const scale = period === 'hour' ? 1 / HOURS_PER_YEAR : 1
    result = {
      version: estimator.worldVersion ?? estimator.version,
      min: round(median(lows) * scale, period), max: round(median(highs) * scale, period), mid: round(median(mids) * scale, period),
      currency: 'USD', period, occupation: occupation || 'All occupations',
      area: country ? country.replace(/\b\p{L}/gu, (letter) => letter.toUpperCase()) : 'Worldwide', level, figure: 'region',
      credit: `${worldSalaryCredits('')} No earnings data exists for this country: the figure is the median of the estimates for ${used.length} ${groupIndex < groups.length - 1 ? 'neighbouring' : 'other'} countries (${used.join(', ')}), in US dollars at rough exchange rates.`,
    }
    break
  }
  if (regionalCache.size > 5000) regionalCache.clear()
  regionalCache.set(cacheKey, result)
  return result
}

/** The US, when the title matches no occupation: all employees' mean earnings at the job's level. */
function usGenericEstimateFor(job: ScrapedJob, estimator: Estimator): JobSalaryEstimate | null {
  const generic = estimator.estimateUsGeneric({ title: String(job.name ?? ''), meta: job.meta })
  if (!generic) return null
  const partTime = /part[\s-]*time|per diem|hourly/i.test(`${job.type ?? ''} ${job.name ?? ''}`)
  const period: 'hour' | 'year' = partTime || generic.yearMid < HOURLY_BELOW ? 'hour' : 'year'
  const scale = period === 'hour' ? 1 / HOURS_PER_YEAR : 1
  return {
    version: estimator.version, min: round(generic.yearLow * scale, period), max: round(generic.yearHigh * scale, period), mid: round(generic.yearMid * scale, period),
    currency: 'USD', period, occupation: 'All occupations', area: 'US', level: generic.level, figure: 'total', credit: SALARY_DATA_CREDITS,
  }
}

/**
 * Loads the estimator's data and its first-use tables now, at startup, instead of in a visitor's first search: a cold
 * Companies search spent ~3.8 s of its page details here (2026-10-07, python/experiments/tools/company_search_profile.mts).
 */
export function warmSalaryEstimates(): void {
  if (!isSalaryEstimatesEnabled()) return
  const started = Date.now()
  salaryEstimateFor({ name: 'Registered Nurse', location: 'Boston, MA, USA' } as ScrapedJob)
  salaryEstimateFor({ name: 'Software Engineer', location: 'Berlin, Germany' } as ScrapedJob)
  console.log(`[Salary] Estimates ready in ${Date.now() - started} ms.`)
}

/** A job's estimated pay, or null: it has pay already, or its title matches no occupation well, or its country has no figures. */
export function salaryEstimateFor(job: ScrapedJob): JobSalaryEstimate | null {
  if (hasPay(job)) return null
  const estimator = getSalaryEstimator()
  if (!estimator) return null
  const estimate = estimator.estimate({ title: String(job.name ?? ''), location: String(job.location ?? ''), meta: job.meta })
  if (!estimate.us) {
    // The occupation's figures for the country, else the country's all-employee figure, else its region's (never nothing).
    const country = detectJobCountry(job)
    if (/^(?:united states(?: of america)?|usa?)$/i.test(country ?? '')) return usGenericEstimateFor(job, estimator)
    return worldEstimateFor(job, estimator) ?? regionalEstimateFor(job, estimator, country)
  }
  if (!estimate.soc || !estimate.hourMid || !estimate.hourLow || !estimate.hourHigh) return usGenericEstimateFor(job, estimator)
  const level = employerLevel(employerKey(job))
  const factor = level && level.jobs > 0 ? level.factor : 1
  const annualMedian = estimator.annualMedian(estimate.soc)
  const partTime = /part[\s-]*time|per diem|hourly/i.test(`${job.type ?? ''} ${job.name ?? ''}`)
  const period: 'hour' | 'year' = partTime || (annualMedian !== null && annualMedian < HOURLY_BELOW) ? 'hour' : 'year'
  const scale = period === 'hour' ? factor : factor * HOURS_PER_YEAR
  return {
    version: estimator.version,
    min: round(estimate.hourLow * scale, period),
    max: round(estimate.hourHigh * scale, period),
    mid: round(estimate.hourMid * scale, period),
    currency: 'USD',
    period,
    occupation: estimate.occupation ?? '',
    area: estimate.area === 'state' && estimate.state ? estimate.state : 'US',
    level: estimate.level,
    ...(factor !== 1 ? { employerFactor: Math.round(factor * 100) / 100, employerJobs: level?.jobs } : {}),
    credit: SALARY_DATA_CREDITS,
  }
}

// A page is well under this; a request for a whole result set (thousands) gets estimates on its first jobs only.
const MAX_ESTIMATES_PER_CALL = 200

/** The page of results a search returns, with estimated pay on jobs that give none (copies; nothing is stored). */
export function withSalaryEstimates<T extends { job: ScrapedJob }>(wrappers: readonly T[]): T[] {
  if (!isSalaryEstimatesEnabled()) return [...wrappers]
  return wrappers.map((wrapper, index) => {
    if (index >= MAX_ESTIMATES_PER_CALL) return wrapper
    try {
      const estimate = salaryEstimateFor(wrapper.job)
      return estimate ? { ...wrapper, job: { ...wrapper.job, salary_estimate: estimate } } : wrapper
    } catch (error) {
      console.warn('[Salary] Estimate failed:', error)
      return wrapper
    }
  })
}
