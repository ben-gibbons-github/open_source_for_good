import type { ScrapedJob } from '../../../scraping/core/ScrapedJob.js'
import { detectCountryFromLocation, getJobLocations, isHybridJob, isRemoteJob } from '../../searchDistance/SearchDistance.js'
import { normalizeExactCompanyName, normalizeExactUrl } from '../helpers.js'
import type { FilteringContext } from './types.js'
import { getIndexedJobInfo } from '../../../searchIndex/indexedJobInfo.js'
import { jobSeniorityCode } from '../../../searchIndex/seniority.js'
import { isRedFlagHidden } from '../../scorecard/RedFlagHiding.js'
import { middlemanFor } from '../../../scraping/core/MiddlemanEmployers.js'
import { isHiddenForPay } from '../../../salary/MinimumWage.js'

export function isEligibleJob(job: ScrapedJob, context: FilteringContext): boolean {
  const sourceUrl = normalizeExactUrl(job.source_url)
  const companyName = normalizeExactCompanyName(job.company_name)

  if (sourceUrl && context.hiddenJobUrls.has(sourceUrl)) {
    return false
  }

  // A closed posting (its page is gone) only when the searcher asked to see them.
  if (job.is_closed && !context.includeClosedJobs) {
    return false
  }

  if (companyName && context.hiddenCompanies.has(companyName)) {
    return false
  }

  // A full-time job posting pay far below its country's minimum wage (MinimumWage.ts; the owner's ask, 2026-10-08).
  if (isHiddenForPay(job)) {
    return false
  }

  // Employers with serious red flags are left out of the live site (RedFlagHiding.ts; the owner's decision, 2026-10-03).
  if (isRedFlagHidden(job.scrapedEmployer?.name ?? job.company_name) || isRedFlagHidden(job.company_name)) {
    return false
  }

  // The staffing agency and job board filter (a visitor's ask, 2026-10-08): the jobs whose employer shown is one, as the job
  // tile's badge marks them (markMiddlemanEmployers), left out or kept alone.
  const middlemen = context.middlemen ?? 'include'
  if (middlemen !== 'include' && isShownUnderMiddleman(job, context) !== (middlemen === 'only')) {
    return false
  }

  // The seniority filter: the index already chose its candidates by level (jobs.seniority); jobs from the pool are read here.
  const levels = context.seniorityLevels ?? []
  if (levels.length > 0 && !getIndexedJobInfo(job) && !levels.includes(jobSeniorityCode(job, String(job.description ?? '')))) {
    return false
  }

  if (isHybridJob(job)) {
    return context.includeHybridJobs
  }

  if (!context.includeRemoteJobs && isRemoteJob(job)) {
    return false
  }

  if (!context.includeInPersonJobs && !isRemoteJob(job)) {
    return false
  }

  return true
}

// One answer per source and employer name in a search: most candidates share their employer with others.
const middlemanMemo = new WeakMap<FilteringContext, Map<string, boolean>>()

/** Whether the job's employer shown is a staffing agency or a job board (not a feed, whose jobs show "Employer not named"). */
function isShownUnderMiddleman(job: ScrapedJob, context: FilteringContext): boolean {
  const componentName = getIndexedJobInfo(job)?.componentName ?? String(job.source ?? '')
  const key = `${componentName}\u0000${job.company_name}`
  let memo = middlemanMemo.get(context)
  if (!memo) {
    memo = new Map()
    middlemanMemo.set(context, memo)
  }
  let shown = memo.get(key)
  if (shown === undefined) {
    const middleman = middlemanFor(componentName, job.company_name)
    shown = middleman !== null && middleman.kind !== 'feed'
    memo.set(key, shown)
  }
  return shown
}

export function matchesPromptVersionFilter(job: ScrapedJob, promptVersionFilter: string): boolean {
  if (promptVersionFilter.length === 0) {
    return true
  }

  const promptVersion = String(job.scrapedEmployer?.promptVersion ?? '').trim() || '1.0'
  return promptVersion === promptVersionFilter
}

export function matchesSourceSearchCountry(
  job: ScrapedJob,
  sourceSearchCountry: string | null,
  isUserRated: boolean,
  locationCountryCache: Map<string, string | null>,
): boolean {
  if (!sourceSearchCountry) {
    return true
  }

  if (isUserRated) {
    return true
  }

  const locations = getJobLocations(job)
  const knownCountries: string[] = []

  for (const location of locations) {
    if (!locationCountryCache.has(location)) {
      locationCountryCache.set(location, detectCountryFromLocation(location))
    }

    const country = locationCountryCache.get(location)
    if (country !== null && country !== undefined) {
      knownCountries.push(country)
    }
  }

  if (knownCountries.length === 0) {
    return true
  }

  return knownCountries.includes(sourceSearchCountry)
}
