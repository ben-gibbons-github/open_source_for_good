import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import type { RankedJobWrapper, ScoreWeights } from '../SearchInterfaces.js'
import { rankSearchResults } from '../searchMain/ranking.js'
import type { EmployerImpactCategory } from '../EmployerImpactCategory.js'
import { getEmployerRecordByName } from './buildEmployerIndex.js'
import { hydrateWrappers } from '../../searchIndex/indexedJobs.js'
import { getIndexedEmployerRecord, indexedCompanyJobs, isIndexServing } from '../../searchIndex/indexServer.js'
import { scoreEmployer, withPageDetails } from './scoreEmployer.js'
import type { RankedEmployerWrapper } from './EmployerSearchInterfaces.js'
import { isRedFlagHidden } from '../scorecard/RedFlagHiding.js'

/**
 * A dedicated pathway for "show me everything this one employer has posted" — the view opened by
 * clicking an employer in the Companies tab. Deliberately separate from SearchMain's general
 * query/filter pipeline (that pipeline is built around free-text search across the whole corpus);
 * here the "filter" is just an exact employer-name match, then the existing job-ranking logic scores
 * and sorts the result the same way Discover would.
 */
export interface CompanyJobsPayload {
  companyName?: string
  resumeText?: string
  scoreWeights?: ScoreWeights
  /** Show its jobs whose posting has closed (page gone); left out by default. */
  includeClosedJobs?: boolean
  hiddenJobUrls?: string[]
  prioritizedEmployerImpactCategory?: EmployerImpactCategory | null
  /** Search within the employer's jobs: only those matching every word. */
  query?: string
  start?: number
  end?: number
}

export interface CompanyJobsResult {
  matched: RankedJobWrapper[]
  size: number
  /** How many of its jobs the view shows before the search words (to tell "no matches" from "no jobs"). */
  totalBeforeQuery: number
  companyName: string
  employer: RankedEmployerWrapper | null
}

function normalizeCompanyName(value: string | undefined | null): string {
  return String(value ?? '').trim().toLowerCase()
}

/** Every word of the query in the job's text (the in-memory backend's search within an employer). */
function matchesEveryWord(job: ScrapedJob, query: string): boolean {
  const text = [job.name, job.company_name, job.type, job.description]
    .map((value) => String(value ?? '').toLowerCase()).join(' ')
  return query.toLowerCase().split(/\s+/).filter(Boolean).every((word) => text.includes(word))
}

class SearchCompanyJobs {
  async search(jobs: ScrapedJob[], payload: CompanyJobsPayload): Promise<CompanyJobsResult> {
    const companyKey = normalizeCompanyName(payload.companyName)
    // An employer with serious red flags has no page on the live site (RedFlagHiding.ts).
    if (!companyKey || isRedFlagHidden(payload.companyName)) {
      return { matched: [], size: 0, totalBeforeQuery: 0, companyName: '', employer: null }
    }

    const hiddenJobUrls = new Set((payload.hiddenJobUrls ?? []).map((url) => String(url ?? '').trim()))
    const includeClosedJobs = payload.includeClosedJobs === true
    // SEARCH_BACKEND=index: the company's jobs come from the search index (light jobs; the returned
    // page gets full postings).
    const indexServing = isIndexServing()
    const inView = (job: ScrapedJob) => (
      normalizeCompanyName(job.company_name) === companyKey
      && !hiddenJobUrls.has(String(job.source_url ?? '').trim())
      && (includeClosedJobs || !job.is_closed)
    )
    const viewJobs = (indexServing ? indexedCompanyJobs(companyKey) : jobs).filter(inView)
    const query = typeof payload.query === 'string' ? payload.query.trim() : ''
    const companyJobs = !query
      ? viewJobs
      : indexServing
        ? indexedCompanyJobs(companyKey, Number.MAX_SAFE_INTEGER, query).filter(inView)
        : viewJobs.filter((job) => matchesEveryWord(job, query))

    const resumeText = typeof payload.resumeText === 'string' ? payload.resumeText : ''
    const employerRecord = indexServing ? await getIndexedEmployerRecord(payload.companyName ?? '') : getEmployerRecordByName(jobs, payload.companyName ?? '')
    const employer = employerRecord
      ? await withPageDetails(scoreEmployer(employerRecord, payload.scoreWeights), companyJobs)
      : null

    const { sortedByUserRatingWrappers } = rankSearchResults({
      preFilteredJobs: companyJobs,
      searchPayload: {
        scoreWeights: payload.scoreWeights,
        prioritizedEmployerImpactCategory: payload.prioritizedEmployerImpactCategory,
      },
      logFlags: {},
      resumeText,
      debugEnabled: false,
      userRatingMode: 'none',
      companyRatingMap: new Map(),
    })

    const start = Number.isInteger(payload.start) ? Number(payload.start) : 0
    const end = Number.isInteger(payload.end) ? Number(payload.end) : sortedByUserRatingWrappers.length
    const shouldReturnWholeSet = start < 0 || end < 0 || end <= start
    const displayName = viewJobs[0]?.company_name?.trim() || payload.companyName?.trim() || ''

    return {
      matched: hydrateWrappers(shouldReturnWholeSet ? sortedByUserRatingWrappers : sortedByUserRatingWrappers.slice(start, end)),
      size: sortedByUserRatingWrappers.length,
      totalBeforeQuery: viewJobs.length,
      companyName: displayName,
      employer,
    }
  }
}

export default SearchCompanyJobs
