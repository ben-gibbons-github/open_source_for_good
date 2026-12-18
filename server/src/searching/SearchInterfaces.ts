import type { CitationSource } from './scorecard/EmployerScorecardStore.js'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'
import type { LocationScoreDebugInfo } from './searchDistance/SearchDistance.js'
import type { EmployerImpactCategory } from './EmployerImpactCategory.js'

/**
 * Weights for scoring different aspects of job matches
 */
export interface ScoreWeights {
  resume: number
  impact: number
  location: number
  fresh: number
  audit: number
  qualityOfLife: number
  /** 2026-10-15: pay's weight; absent or 0 leaves salary out of the search (SalaryScore.ts). */
  salary?: number
}

/**
 * Per-submodule logging controls for search pipeline
 */
export interface SearchLogFlags {
  searchMain?: boolean
  query?: boolean
  resume?: boolean
  impact?: boolean
  location?: boolean
  fresh?: boolean
  audit?: boolean
}

export type SearchCommand = 'AIAuditAllJobsInThisSearch'
export type UserRatingMode = 'none' | 'sort' | 'ratedOnly' | 'hideRated'

export interface UserRatingFilterPayload {
  ratedJobUrls?: string[]
  ratedCompanies?: string[]
}

export interface UserRatingsPayload {
  jobRatingsByUrl?: Record<string, number>
  companyRatingsByName?: Record<string, number>
}

export interface AddedJobPayload {
  name?: string
  company_name?: string
  location?: string
  remote?: string
  type?: string
  description?: string
  source_url?: string
  posted?: string
  userScore?: number | null
}

/** The staffing agency and job board filter (SearchPayload.middlemen). */
export type MiddlemanFilter = 'include' | 'exclude' | 'only'

/**
 * Search parameters and configuration
 */
export interface SearchPayload {
  query?: string
  resumeText?: string
  locationText?: string
  promptVersionFilter?: string
  includeRemoteJobs?: boolean
  includeInPersonJobs?: boolean
  includeHybridJobs?: boolean
  /** Show jobs whose posting has closed (page gone); left out by default. */
  includeClosedJobs?: boolean
  /**
   * Jobs whose employer shown is a staffing agency or a job board (the job tile's badge; MiddlemanEmployers.ts): 'include'
   * (the default), 'exclude' to leave them out, or 'only' for nothing else.
   */
  middlemen?: MiddlemanFilter
  /**
   * Only jobs at these levels (intern, entry, mid, senior, lead, manager, director, executive; searchIndex/seniority.ts),
   * as the posting or its title states them; absent or empty for any level.
   */
  seniority?: string[] | string
  userRatingMode?: UserRatingMode
  userRatings?: UserRatingsPayload
  userRatingFilter?: UserRatingFilterPayload
  start?: number
  end?: number
  location?: string
  resume?: object
  scoreWeights?: ScoreWeights
  /** 2026-10-15: keep only jobs whose pay (posted, else estimated) is inside this band, US dollars a year. */
  salaryBand?: { minUsd?: number; maxUsd?: number }
  /** 2026-12-15: how pay becomes a score: 'curved' (default) or 'flat' (2 points per $1k, no ceiling). */
  salaryModel?: 'curved' | 'flat'
  searchLogFlags?: SearchLogFlags
  hiddenJobUrls?: string[]
  hiddenCompanies?: string[]
  prioritizedEmployerImpactCategory?: EmployerImpactCategory | null
  addedJobs?: AddedJobPayload[]
  command?: SearchCommand
  [key: string]: any
}

/**
 * Individual scores for different ranking criteria
 */
export interface JobScores {
  resume: number
  impact: number
  location: number
  fresh: number
  audit: number
  qualityOfLife: number
  /** 0-1 from the job's pay, set only when the search weighs salary or bands it (SalaryScore.ts). */
  salary?: number
  /** The salary score is from the job's estimated pay, not posted pay. */
  salaryEstimated?: boolean
}

/**
 * AI data attached per ranked result so client can render loaded-state indicators
 */
export interface JobAiPayload {
  /** The sources the summaries cite as [n] (EmployerScorecardStore.citedSources), when they cite any. */
  sources?: CitationSource[]
  /** In dev mode only: why the live site hides this employer (RedFlagHiding.ts), when it would. */
  liveSiteHidden?: string[]
  /** Dev mode only: who wrote the employer's applied answer (a Gemini model or claude-hand:READER) and when. */
  scoredBy?: { by: string; at?: string }
  /** Dev builds only: the blind readers' averaged grades (DevReaderGrades.ts). */
  readerGrade?: { overall: number; impact: number; org: number; qol: number; readings: number }
  /** The day the summaries were written (YYYY-MM-DD) and the prompt version (EmployerScorecardStore.summaryProvenance). */
  evaluatedAt?: string
  promptVersion?: string
  audit: {
    hasData: boolean
    score: number
    redFlagScore: number
    summary: string
    redFlagSummary: string
  }
  impact: {
    hasData: boolean
    score: number
    summary: string
  }
  qualityOfLife: {
    hasData: boolean
    score: number
    summary: string
  }
}

export interface SearchAiCoverage {
  auditPercent: number
  impactPercent: number
  qualityOfLifePercent: number
  geocodedPercent: number
  totalMatched: number
}

export interface SearchScoreBucket {
  start: number
  end: number
  count: number
}

export interface SearchResultMeta {
  aiCoverage: SearchAiCoverage
  scoreDistribution: SearchScoreBucket[]
  appliedFilters: {
    includeRemoteJobs: boolean
    includeInPersonJobs: boolean
    userRatingMode: UserRatingMode
    promptVersionFilter: string | null
  }
  debugInfo?: SearchDebugInfo
}

export interface SearchDebugInfo {
  cacheHit?: boolean
  userLat: number | null
  userLon: number | null
  locationText: string
  query: string
  totalJobsInput: number
  totalJobsVisible: number
  totalJobsMatched: number
  timings: {
    filterMs: number
    queryMatchMs: number
    userGeocodeMs: number
    // geocoding
    jobGeocodeMs: number
    jobGeoHadCoords: number
    jobGeoNewlyGeocoded: number
    jobGeoSkipped: number
    // scoring breakdown
    scoreTotalMs: number
    scoreResumeMs: number
    scoreLocationMs: number
    scoreFreshnessMs: number
    scoreAuditMs: number
    scoreQolMs: number
    scoreImpactMs: number
    scoreSortMs: number
    // other
    userRatingSortMs: number
    totalMs: number
  }
  exclusions: {
    hiddenByUrl: number
    hiddenByCompany: number
    remoteJobsFiltered: number
    userRatingFiltered: number
    promptVersionFiltered: number
    userRatingFilterMode: string
    queryMismatch: number
  }
}

/**
 * Wrapper combining a job with its scores and total score
 */
export interface RankedJobWrapper {
  job: ScrapedJob
  scores: JobScores
  totalScore: number
  /** 2026-10-16: the total on the 0-1 scale (totalScore over the search's weights as the server applies them, salary and the
   * layer's factors included), so a tile shows the total the ranking used. */
  totalNormalized?: number
  /** 2026-10-17 (the owner: "a total score calculation popover for when you hover the total"): the total's parts, each
   * score with the weight the ranking gave it (the visitor's weight times the layer's factor), so the job tray can show
   * the sum. `assumed` marks a salary counted at the page's median (no pay known); `bonus` is a job the visitor added. */
  totalParts?: { parts: Array<{ key: string; score: number; weight: number; assumed?: boolean }>; bonus?: number }
  debug_flag?: string
  aiPayload?: JobAiPayload
  employerImpactCategories?: EmployerImpactCategory[]
  isEligibleForEmployerImpactBadges?: boolean
  employerImpactBadgeEligibilityReason?: string
  debugInfo?: {
    lat: number | null
    lon: number | null
    location: LocationScoreDebugInfo
    promptVersion: string
    aiPrompt?: string
    aiCacheKey?: string
  }
}
