import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import { USD_PER_UNIT } from '../scraping/core/SalaryText.js'
import { employerLevelStamp, isSalaryEstimatesEnabled, salaryEstimateFor } from './SalaryEstimates.js'

// A job's pay as a score for the search (the owner, 2026-10-15: "Add a feature toggle to allow salary to factor into the
// searching algorithm"). Posted pay first; a job that posts none takes its estimate (SalaryEstimates.ts), marked as
// estimated. The score runs 0-100 and curves off after $100k a year: 80 at $100k, then toward 100. Scores are kept per
// job object with the pay fields they were worked out from, so a job whose posted pay changes is scored again.
// Off with SALARY_SCORING_ENABLED=false; nothing here runs while a search gives salary no weight and no band.

export interface JobSalaryScore {
  /** 0-1, as the search's other scores (the client shows it times 100). */
  score: number
  /** US dollars a year the score was read from. */
  annualUsd: number
  /** From the job's estimated pay, not its posted pay. */
  estimated: boolean
}

const HOURS_PER: Record<string, number> = { hour: 1, day: 8, week: 40, month: 2080 / 12, year: 2080 }
const HOURS_PER_YEAR = 2080
const KNEE_USD = 100_000
const AT_KNEE = 0.8

export function isSalaryScoringEnabled(): boolean {
  return process.env.SALARY_SCORING_ENABLED?.trim().toLowerCase() !== 'false'
}

/** 0-1 from US dollars a year: straight up to 0.8 at $100k, then easing toward 1 ($200k about 0.93, $300k about 0.97). */
export function salaryScoreFromAnnualUsd(annualUsd: number): number {
  if (!Number.isFinite(annualUsd) || annualUsd <= 0) return 0
  if (annualUsd <= KNEE_USD) return AT_KNEE * annualUsd / KNEE_USD
  return AT_KNEE + (1 - AT_KNEE) * (1 - Math.exp(-(annualUsd - KNEE_USD) / KNEE_USD))
}

/**
 * The scoring model (the owner, 2026-12-15): 'curved' is the score above (80 at $100k, easing toward 100); 'flat' is a
 * straight line, every extra $1k worth 2 more points (0.02), with no ceiling, so $100k scores 200 points and a pay over
 * $50k is above 100%.
 */
export type SalaryModel = 'curved' | 'flat'
export const POINTS_PER_THOUSAND_FLAT = 2

export function salaryModelOf(value: unknown): SalaryModel {
  return value === 'flat' ? 'flat' : 'curved'
}

/** 0-1 scale score (flat can go above 1) for US dollars a year under a model. */
export function salaryScoreForModel(annualUsd: number, model: SalaryModel = 'curved'): number {
  if (model !== 'flat') return salaryScoreFromAnnualUsd(annualUsd)
  if (!Number.isFinite(annualUsd) || annualUsd <= 0) return 0
  return annualUsd / 1000 * POINTS_PER_THOUSAND_FLAT / 100
}

function positive(value: unknown): number | undefined {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number) && number > 0 ? number : undefined
}

// Above this a posted yearly figure is a misread (a peso amount labelled dollars, "1,000,000 EUR" for a working student:
// 12 of 56,000 sampled postings, 2026-10-17); the estimate stands in.
const MAX_PLAUSIBLE_ANNUAL_USD = 1_000_000

/** A posting's pay period, or one its figures can only be: US pay under $150 with no period given is hourly (EdJoin). */
function periodOf(job: ScrapedJob, low?: number, high?: number): string {
  const period = String(job.salary_period ?? '')
  if (period) return period
  const top = Math.max(low ?? 0, high ?? 0)
  return String(job.salary_currency ?? '').toUpperCase() === 'USD' && top > 0 && top < 150 ? 'hour' : ''
}

/** Posted pay in US dollars a year (the middle of a range), or null. Pay a source estimated isn't posted pay. */
export function postedAnnualUsd(job: ScrapedJob): number | null {
  if (isSourceEstimate(job)) return null
  return annualUsdOf(job)
}

/** A source's own estimate (Adzuna's predicted salaries), marked on save (JobEnrichment.ts). */
function isSourceEstimate(job: ScrapedJob): boolean {
  return job.salary_is_estimated === true || job.salary_source === 'estimated' || job.salary_source === 'ai_estimate'
}

function annualUsdOf(job: ScrapedJob): number | null {
  const low = positive(job.salary_min)
  const high = positive(job.salary_max)
  const hours = HOURS_PER[periodOf(job, low, high)]
  const rate = USD_PER_UNIT[String(job.salary_currency ?? '').toUpperCase()]
  if (!(low || high) || !hours || !rate) return null
  const mid = ((low ?? high!) + (high ?? low!)) / 2
  const annual = mid / hours * HOURS_PER_YEAR * rate
  return annual > MAX_PLAUSIBLE_ANNUAL_USD ? null : annual
}

// Estimates by everything an estimate reads (title, place, employer, type, meta, tags): most of a result set shares them.
const ESTIMATE_MEMO_LIMIT = 200_000
const estimateMemo = new Map<string, number | null>()

function estimatedAnnualUsd(job: ScrapedJob): number | null {
  if (!isSalaryEstimatesEnabled()) return null
  const extra = job.meta || job.tags ? JSON.stringify([job.meta ?? null, job.tags ?? null]) : ''
  // With the employer's pay level as known now (employerLevelStamp): an estimate made before it was worked out isn't
  // reused after it is.
  const key = `${job.name ?? ''}\u0000${job.location ?? ''}\u0000${job.company_name ?? ''}\u0000${job.type ?? ''}\u0000${extra}\u0000${employerLevelStamp(job)}`
  const known = estimateMemo.get(key)
  if (known !== undefined) return known
  const estimate = salaryEstimateFor(job)
  const rate = estimate ? USD_PER_UNIT[estimate.currency.toUpperCase()] : undefined
  const value = !estimate || !rate || !(estimate.mid > 0) ? null : (estimate.period === 'hour' ? estimate.mid * HOURS_PER_YEAR : estimate.mid) * rate
  if (estimateMemo.size >= ESTIMATE_MEMO_LIMIT) estimateMemo.clear()
  estimateMemo.set(key, value)
  return value
}

/** A search's allowance for working out new estimates (about a millisecond each the first time a title is seen). */
export interface EstimateBudget { deadlineMs: number }
export const ESTIMATE_BUDGET_MS = 150

export function estimateBudget(ms = ESTIMATE_BUDGET_MS): EstimateBudget {
  return { deadlineMs: performance.now() + ms }
}

interface Cached { fingerprint: string; value: JobSalaryScore | null }
const cache = new WeakMap<ScrapedJob, Cached>()

function fingerprint(job: ScrapedJob): string {
  return `${job.salary_min ?? ''}|${job.salary_max ?? ''}|${job.salary_period ?? ''}|${job.salary_currency ?? ''}|${job.salary_source ?? ''}|${job.name ?? ''}|${employerLevelStamp(job)}`
}

/**
 * A job's salary score: posted pay, else its estimate (worked out only while the budget lasts; a job left over gets null
 * this time and its estimate on a later search). Null when neither is known.
 */
export function jobSalaryScore(job: ScrapedJob, budget?: EstimateBudget): JobSalaryScore | null {
  const print = fingerprint(job)
  const hit = cache.get(job)
  if (hit && hit.fingerprint === print) return hit.value
  const posted = postedAnnualUsd(job)
  if (posted !== null) {
    const value = { score: salaryScoreFromAnnualUsd(posted), annualUsd: posted, estimated: false }
    cache.set(job, { fingerprint: print, value })
    return value
  }
  // A source's own estimate (Adzuna) before ours: it is the figure the tile shows, marked as an estimate there too.
  const sourceEstimate = isSourceEstimate(job) ? annualUsdOf(job) : null
  if (sourceEstimate !== null) {
    const value = { score: salaryScoreFromAnnualUsd(sourceEstimate), annualUsd: sourceEstimate, estimated: true }
    cache.set(job, { fingerprint: print, value })
    return value
  }
  if (budget && performance.now() > budget.deadlineMs) return null
  let estimated: number | null = null
  try {
    estimated = estimatedAnnualUsd(job)
  } catch {
    estimated = null
  }
  const value = estimated !== null ? { score: salaryScoreFromAnnualUsd(estimated), annualUsd: estimated, estimated: true } : null
  cache.set(job, { fingerprint: print, value })
  return value
}

/** A search's salary band in US dollars a year; either end may be open. */
export interface SalaryBand { minUsd?: number; maxUsd?: number }

export function salaryBandOf(value: unknown): SalaryBand | null {
  if (!value || typeof value !== 'object') return null
  const raw = value as Record<string, unknown>
  const minUsd = positive(raw.minUsd)
  const maxUsd = positive(raw.maxUsd)
  return minUsd || maxUsd ? { minUsd, maxUsd } : null
}

/** Whether a job's pay (posted or estimated) is inside the band; a job whose pay isn't known is left out. */
export function inSalaryBand(salary: JobSalaryScore | null, band: SalaryBand): boolean {
  if (!salary) return false
  if (band.minUsd !== undefined && salary.annualUsd < band.minUsd) return false
  if (band.maxUsd !== undefined && salary.annualUsd > band.maxUsd) return false
  return true
}

/** An employer's salary score: the mean of its jobs' posted pay (estimates where none is posted), with how many counted. */
export function employerSalaryScore(jobs: readonly ScrapedJob[], budget?: EstimateBudget): (JobSalaryScore & { jobs: number }) | null {
  const posted: number[] = []
  const estimated: number[] = []
  for (const job of jobs) {
    const salary = jobSalaryScore(job, budget)
    if (salary) (salary.estimated ? estimated : posted).push(salary.annualUsd)
  }
  const use = posted.length > 0 ? posted : estimated
  if (use.length === 0) return null
  const annualUsd = use.reduce((sum, v) => sum + v, 0) / use.length
  return { score: salaryScoreFromAnnualUsd(annualUsd), annualUsd, estimated: posted.length === 0, jobs: use.length }
}


/** How long a search may spend estimating pay for the jobs ranked highest before salary counts (2026-10-16). */
export const RANKING_ESTIMATE_MS = 400

/**
 * Salary into each job's total (the owner, 2026-10-16: "salary total scoring is still messed up & not counted towards job
 * scoring total"). Posted pay is scored for every job; estimates, which cost time, go to the jobs ranked highest without
 * salary first, so the jobs a visitor sees are the ones scored (before this, the estimate budget went to whichever jobs came
 * first in the unsorted list). A job whose pay isn't known in time counts at the median salary score of the jobs that are
 * scored, so it is neither lifted nor sunk by the clock; its own score is shown only once it is worked out.
 */
export function addSalaryToTotals(wrappers: Array<{ job: ScrapedJob; scores: { salary?: number; salaryEstimated?: boolean }; totalScore: number }>, weight: number, model: SalaryModel = 'curved'): void {
  const expired: EstimateBudget = { deadlineMs: -Infinity }
  const waiting: number[] = []
  wrappers.forEach((wrapper, index) => {
    const salary = jobSalaryScore(wrapper.job, expired)   // posted pay or an estimate already worked out: no new estimate
    if (salary) {
      wrapper.scores.salary = salaryScoreForModel(salary.annualUsd, model)
      if (salary.estimated) wrapper.scores.salaryEstimated = true
    } else {
      waiting.push(index)
    }
  })
  waiting.sort((a, b) => wrappers[b].totalScore - wrappers[a].totalScore)
  const budget = estimateBudget(RANKING_ESTIMATE_MS)
  for (const index of waiting) {
    if (performance.now() > budget.deadlineMs) break
    const salary = jobSalaryScore(wrappers[index].job, budget)
    if (salary) {
      wrappers[index].scores.salary = salaryScoreForModel(salary.annualUsd, model)
      if (salary.estimated) wrappers[index].scores.salaryEstimated = true
    }
  }
  const known = wrappers.map((wrapper) => wrapper.scores.salary).filter((score): score is number => typeof score === 'number').sort((a, b) => a - b)
  const median = known.length > 0 ? known[Math.floor(known.length / 2)] : 0.5
  for (const wrapper of wrappers) wrapper.totalScore += (wrapper.scores.salary ?? median) * weight
}

/**
 * The page a search returns, with each job's salary score where it can be worked out in time, whether or not the search
 * weighs salary (the owner, 2026-10-16: every hoverable salary shows its score). The total is not touched.
 */
export function withSalaryScores<T extends { job: ScrapedJob; scores?: { salary?: number; salaryEstimated?: boolean } }>(wrappers: T[], ms = 300, model: SalaryModel = 'curved'): T[] {
  if (!isSalaryScoringEnabled()) return wrappers
  const budget = estimateBudget(ms)
  for (const wrapper of wrappers) {
    if (!wrapper.scores || typeof wrapper.scores.salary === 'number') continue
    const salary = jobSalaryScore(wrapper.job, budget)
    if (salary) {
      wrapper.scores.salary = salaryScoreForModel(salary.annualUsd, model)
      if (salary.estimated) wrapper.scores.salaryEstimated = true
    }
  }
  return wrappers
}
