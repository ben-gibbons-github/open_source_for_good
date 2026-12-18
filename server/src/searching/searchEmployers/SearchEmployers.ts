import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { normalizePromptVersionFilter } from '../searchMain/helpers.js'
import { geocodeUserLocation } from '../searchDistance/geocode.js'
import { isEmployerImpactCategory, type EmployerImpactCategory } from '../EmployerImpactCategory.js'
import { getEmployerIndex } from './buildEmployerIndex.js'
import { scoreEmployer, withPageDetails } from './scoreEmployer.js'
import { isHybridJob, isRemoteJob } from '../searchDistance/remote.js'
import type { EmployerRecord, EmployerSearchPayload, EmployerSearchResult, RankedEmployerWrapper } from './EmployerSearchInterfaces.js'
import { isIndexServing, searchIndexedEmployers } from '../../searchIndex/indexServer.js'
import { isRedFlagHidden } from '../scorecard/RedFlagHiding.js'
import { employerQueryTerms } from '../../searchIndex/searchText.js'

function normalizeCompanyName(value: string | undefined | null): string {
  return String(value ?? '').trim().toLowerCase()
}

function employerMatchesQuery(record: EmployerRecord, queryTerms: string[]): boolean {
  if (queryTerms.length === 0) {
    return true
  }
  const haystack = [record.name, ...record.jobs.slice(0, 25).map((job) => job.name)]
    .join(' ')
    .toLowerCase()
  return queryTerms.every((term) => haystack.includes(term))
}

export function getEmployerBadgeSlotRank(
  wrapper: Pick<RankedEmployerWrapper, 'employerImpactCategories'>,
  category: EmployerImpactCategory,
): number {
  const slotIndex = wrapper.employerImpactCategories.indexOf(category)
  return slotIndex === -1 ? Number.POSITIVE_INFINITY : slotIndex
}

/**
 * The employer-search analogue of SearchMain: a dedicated, isolated pathway for the "Companies" tab.
 * Employers are scored on 4 metrics (Impact, Quality of Life, Audit, Location) — no resume match or
 * freshness, since neither concept applies to a company as a whole.
 */
class SearchEmployers {
  async search(jobs: ScrapedJob[], payload: EmployerSearchPayload): Promise<EmployerSearchResult> {
    // SEARCH_BACKEND=index: company summaries from the search index instead of grouping every job.
    if (isIndexServing()) {
      return searchIndexedEmployers(payload)
    }
    const rawQuery = typeof payload.query === 'string' ? payload.query : ''
    const queryTerms = employerQueryTerms(rawQuery)

    const hiddenCompanies = new Set((payload.hiddenCompanies ?? []).map((name) => normalizeCompanyName(name)))
    const locationText = typeof payload.locationText === 'string' ? payload.locationText : ''
    const userLocation = locationText.trim().length > 0 ? await geocodeUserLocation(locationText) : null
    const userLat = userLocation?.lat ?? null
    const userLon = userLocation?.lon ?? null
    const includeRemoteJobs = payload.includeRemoteJobs !== false
    const includeInPersonJobs = payload.includeInPersonJobs !== false
    const includeHybridJobs = payload.includeHybridJobs !== false
    const promptVersionFilter = normalizePromptVersionFilter(payload.promptVersionFilter)

    const index = getEmployerIndex(jobs)
    const matchedRecords = index.filter((record) => (
      !hiddenCompanies.has(normalizeCompanyName(record.name))
      && !isRedFlagHidden(record.name)
      && employerMatchesQuery(record, queryTerms)
      && record.jobs.some((job) => (isHybridJob(job) ? includeHybridJobs : isRemoteJob(job) ? includeRemoteJobs : includeInPersonJobs))
      && (!promptVersionFilter || record.employer.promptVersion === promptVersionFilter)
    ))

    const scored: RankedEmployerWrapper[] = matchedRecords.map((record) => scoreEmployer(record, userLat, userLon, payload.scoreWeights))
    const jobsByEmployer = new Map(matchedRecords.map((record) => [record.name, record.jobs]))
    scored.sort((a, b) => b.totalScore - a.totalScore)

    const prioritizedCategory = isEmployerImpactCategory(payload.prioritizedEmployerImpactCategory)
      ? payload.prioritizedEmployerImpactCategory
      : null
    const ranked = prioritizedCategory
      ? [...scored].sort((a, b) => (
        getEmployerBadgeSlotRank(a, prioritizedCategory)
        - getEmployerBadgeSlotRank(b, prioritizedCategory)
      ))
      : scored

    const start = Number.isInteger(payload.start) ? Number(payload.start) : 0
    const end = Number.isInteger(payload.end) ? Number(payload.end) : ranked.length
    const shouldReturnWholeSet = start < 0 || end < 0 || end <= start

    return {
      matched: shouldReturnWholeSet ? ranked : await Promise.all(ranked.slice(start, end).map((wrapper) => withPageDetails(wrapper, jobsByEmployer.get(wrapper.employer.name)))),
      size: ranked.length,
    }
  }
}

export default SearchEmployers
export type { EmployerSearchPayload, EmployerSearchResult, RankedEmployerWrapper } from './EmployerSearchInterfaces.js'
