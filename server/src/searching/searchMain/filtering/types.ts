import type { ScrapedJob } from '../../../scraping/core/ScrapedJob.js'
import type { MiddlemanFilter, SearchLogFlags, SearchPayload, UserRatingMode } from '../../SearchInterfaces.js'

export type { SearchLogFlags, SearchPayload }

export interface SearchFilterAndMatchResult {
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  includeHybridJobs: boolean
  userRatingMode: UserRatingMode
  promptVersionFilter: string
  hiddenJobUrls: Set<string>
  hiddenCompanies: Set<string>
  jobsForSearch: ScrapedJob[]
  matched: ScrapedJob[]
  preFilteredJobs: ScrapedJob[]
  companyRatingMap: Map<string, number>
  filterMs: number
  queryMatchMs: number
  /** With SEARCH_BACKEND=index: how many query words each matched job has, overall and in its title. */
  queryMatchInfo?: Map<ScrapedJob, QueryMatchCounts>
}

export interface QueryMatchCounts {
  matchedTerms: number
  matchedTitleTerms: number
  /** Title words that match exactly, not just by stem ("accountant", not "account"). */
  matchedExactTitleTerms: number
}

export interface RunFilteringInput {
  jobs: ScrapedJob[]
  searchPayload: SearchPayload
  rawQuery: string
  queryTerms: string[]
  logFlags: SearchLogFlags
  logSearchMain: boolean
  hiddenExclusionsEnabled: boolean
}

export interface FilteringContext {
  includeRemoteJobs: boolean
  includeInPersonJobs: boolean
  includeHybridJobs: boolean
  includeClosedJobs: boolean
  /** Staffing agencies and job boards shown as the employer: kept, left out, or the only jobs kept. */
  middlemen: MiddlemanFilter
  /** The seniority filter as index codes (searchIndex/seniority.ts); empty for any level. */
  seniorityLevels: number[]
  userRatingMode: UserRatingMode
  promptVersionFilter: string
  sourceSearchCountry: string | null
  preserveRatedBeyondLimit: boolean
  companyRatingMap: Map<string, number>
  ratedCompanies: Set<string>
  hiddenJobUrls: Set<string>
  hiddenCompanies: Set<string>
}
