import type { CitationSource } from '../scorecard/EmployerScorecardStore.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import type { ScrapedEmployer } from '../../scraping/core/ScrapedEmployer.js'
import type { EmployerImpactCategory } from '../EmployerImpactCategory.js'
import type { ScoreWeights } from '../SearchInterfaces.js'

/**
 * A dedicated search pathway for browsing employers rather than individual jobs (the "Companies" tab).
 * Deliberately separate from SearchInterfaces.ts / SearchMain — employers are scored on 3 metrics
 * (Impact, Quality of Life, Audit) instead of the 5 used for job search, and have no
 * resume-match or freshness concept of their own.
 */

export interface EmployerSearchPayload {
  /** Matched against the employer name. */
  query?: string
  scoreWeights?: ScoreWeights
  promptVersionFilter?: string
  start?: number
  end?: number
  hiddenCompanies?: string[]
  prioritizedEmployerImpactCategory?: EmployerImpactCategory | null
}

/** One employer's 0–1 component scores. Mirrors JobScores but with only the employer-level metrics. */
export interface EmployerScores {
  impact: number
  qualityOfLife: number
  audit: number
}

export interface EmployerAiPayload {
  /** In dev mode only: why the live site hides this employer (RedFlagHiding.ts), when it would. */
  liveSiteHidden?: string[]
  /** Dev mode only: who wrote the employer's applied answer and when. */
  scoredBy?: { by: string; at?: string }
  /** Dev builds only: the blind readers' averaged grades (DevReaderGrades.ts). */
  readerGrade?: { overall: number; impact: number; org: number; qol: number; readings: number }
  /** The sources the summaries cite as [n], when they cite any. */
  sources?: CitationSource[]
  /** Its pages on review sites its research found (Indeed, Glassdoor...), for the employer page's "read more" links. */
  reviewLinks?: Array<{ site: string; url: string }>
  /** The day the summaries were written (YYYY-MM-DD) and the prompt version. */
  evaluatedAt?: string
  promptVersion?: string
  audit: { hasData: boolean; score: number; redFlagScore: number; summary: string; redFlagSummary: string }
  impact: { hasData: boolean; score: number; summary: string }
  qualityOfLife: { hasData: boolean; score: number; summary: string }
}

/**
 * One employer grouped from the master job list: every job posted by that company, plus the shared
 * AI-scored ScrapedEmployer record.
 */
export interface EmployerRecord {
  name: string
  jobs: ScrapedJob[]
  employer: ScrapedEmployer
  employerImpactCategories: EmployerImpactCategory[]
  /**
   * SEARCH_BACKEND=index: the job facts scoreEmployer reads, precomputed (`jobs` is then empty).
   */
  summary?: {
    jobCount: number
    sampleJobTitles: string[]
  }
}

/** One scored, ranked employer result — the employer-search analogue of RankedJobWrapper. */
export interface RankedEmployerWrapper {
  employer: {
    name: string
    jobCount: number
    /** Sample job titles at this employer, for a quick preview before opening its job list. */
    sampleJobTitles: string[]
  }
  scores: EmployerScores
  totalScore: number
  aiPayload?: EmployerAiPayload
  employerImpactCategories: EmployerImpactCategory[]
  isEligibleForEmployerImpactBadges: boolean
  employerImpactBadgeEligibilityReason: string
}

export interface EmployerSearchResult {
  matched: RankedEmployerWrapper[]
  size: number
}
