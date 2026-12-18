import { auditWeightOf, freshWeightOf, impactWeightOf, locationWeightOf, qualityOfLifeWeightOf, resumeWeightOf, salaryWeightOf } from './resumeWeight.js'
import { applyResumeStretch, rememberedStretch, stretchResumeScores } from './resumeStretch.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { clearActiveOperation, setActiveOperation } from '../../server/ServerActivityTracker.js'
import { getEmployerBadgeEligibility } from '../../utils/EmployerBadgeEligibility.js'
import type { JobAiPayload, RankedJobWrapper, SearchLogFlags, SearchPayload, UserRatingMode } from '../SearchInterfaces.js'
import { getLocationScoreDebugInfo } from '../searchDistance/SearchDistance.js'
import { getEmployerImpactCategoriesForJob } from '../EmployerImpactCategoryStore.js'
import { isEmployerImpactCategory, type EmployerImpactCategory } from '../EmployerImpactCategory.js'
import { tokenize } from '../SearchResumeMatch.js'
import { calculateIndividualScores, type ScoreTimings } from '../SearchUtils.js'
import { addSalaryToTotals, estimateBudget, inSalaryBand, isSalaryScoringEnabled, jobSalaryScore, salaryBandOf, salaryModelOf } from '../../salary/SalaryScore.js'
import { buildJobAiLookupKey, getEffectiveUserRating, getJobDebugFlag } from './helpers.js'
import { buildJobAiPayload } from './metrics.js'
import type { QueryMatchCounts } from './filtering/types.js'

export interface RankingResult {
  sortedByUserRatingWrappers: RankedJobWrapper[]
  scoringTimings: ScoreTimings | undefined
  scoreTotalMs: number
  scoreSortMs: number
  scoreRankMs: number
  userRatingSortMs: number
}

export function rankSearchResults(input: {
  preFilteredJobs: ScrapedJob[]
  searchPayload: SearchPayload
  logFlags: SearchLogFlags
  resumeText: string
  locationText: string
  userLat: number | null
  userLon: number | null
  debugEnabled: boolean
  userRatingMode: UserRatingMode
  companyRatingMap: Map<string, number>
  /** SEARCH_BACKEND=index: query words matched per job; decides order ahead of every score. */
  queryMatchInfo?: Map<ScrapedJob, QueryMatchCounts>
  /**
   * 'search' (a search's own candidates): its résumé scores are lifted to its best match (resumeStretch.ts) and the factor
   * remembered; 'remembered' (default: one job's lookup, an employer's jobs): the factor the last search used.
   */
  resumeStretch?: 'search' | 'remembered'
}): RankingResult {
  const {
    preFilteredJobs,
    searchPayload,
    logFlags,
    resumeText,
    locationText,
    userLat,
    userLon,
    debugEnabled,
    userRatingMode,
    companyRatingMap,
    queryMatchInfo,
    resumeStretch = 'remembered',
  } = input

  const scoreRankStart = performance.now()
  const precomputedResumeTokens = resumeText.length > 0 ? Array.from(new Set(tokenize(resumeText))) : []
  const scoringTimings: ScoreTimings | undefined = debugEnabled
    ? { resumeMs: 0, locationMs: 0, freshnessMs: 0, auditMs: 0, qolMs: 0, impactMs: 0 }
    : undefined

  setActiveOperation(`search:score (${preFilteredJobs.length} jobs)`)
  const scoreMapStart = performance.now()
  // 2026-10-15: salary counts only when the search weighs it or bands it; otherwise nothing below runs.
  const salaryWeight = isSalaryScoringEnabled() ? salaryWeightOf(searchPayload.scoreWeights) : 0
  const salaryBand = isSalaryScoringEnabled() ? salaryBandOf(searchPayload.salaryBand) : null
  // A band needs every job's pay, so its filter gets a longer allowance for new estimates (they're kept for later searches).
  const bandBudget = salaryBand ? estimateBudget(1000) : null
  const salaryJobs = salaryBand && bandBudget
    ? preFilteredJobs.filter((job) => inSalaryBand(jobSalaryScore(job, bandBudget), salaryBand))
    : preFilteredJobs
  // A job's AI payload is its employer record's (buildJobAiPayload reads nothing else of the job), and the jobs of one
  // employer share one record here (toLightJobs' memo): built once per record for this ranking (2026-10-17, the server
  // optimizer: ~250 ms a search for 50,000 jobs). Nothing below awaits, so every job sees the same stores, as before; the
  // payloads are only read later (hydrateWrappers rebuilds them for the returned page; forClient shares equal ones).
  const aiPayloadByEmployer = new Map<object, JobAiPayload | undefined>()
  const aiPayloadOf = (job: ScrapedJob): JobAiPayload | undefined => {
    const employer = job.scrapedEmployer
    if (!employer) return buildJobAiPayload(job)
    if (aiPayloadByEmployer.has(employer)) return aiPayloadByEmployer.get(employer)
    const payload = buildJobAiPayload(job)
    aiPayloadByEmployer.set(employer, payload)
    return payload
  }
  const unsortedWrappers = salaryJobs
    .map((job) => {
      const scores = calculateIndividualScores(job, resumeText, locationText, userLat, userLon, logFlags, precomputedResumeTokens, scoringTimings)
      const addedJobBonus = job.source === 'AddedByUser'
        ? Math.max(0.45, Number.isFinite(job.audit_number) ? Number(job.audit_number) / 100 : 0.45)
        : 0
      const totalScore =
        (scores.resume ?? 0) * resumeWeightOf(searchPayload.scoreWeights) +
        (scores.impact ?? 0) * impactWeightOf(searchPayload.scoreWeights) +
        (scores.location ?? 0) * locationWeightOf(searchPayload.scoreWeights) +
        (scores.fresh ?? 0) * freshWeightOf(searchPayload.scoreWeights) +
        (scores.audit ?? 0) * auditWeightOf(searchPayload.scoreWeights) +
        (scores.qualityOfLife ?? 0) * qualityOfLifeWeightOf(searchPayload.scoreWeights) +
        addedJobBonus
      const badgeEligibility = getEmployerBadgeEligibility(job.scrapedEmployer)

      return {
        job,
        scores,
        totalScore,
        debug_flag: getJobDebugFlag(job),
        aiPayload: aiPayloadOf(job),
        employerImpactCategories: getEmployerImpactCategoriesForJob(job),
        isEligibleForEmployerImpactBadges: badgeEligibility.eligible,
        employerImpactBadgeEligibilityReason: badgeEligibility.reason,
        debugInfo: debugEnabled
          ? {
            lat: typeof job.location_lat === 'number' ? job.location_lat : null,
            lon: typeof job.location_lon === 'number' ? job.location_lon : null,
            location: getLocationScoreDebugInfo(userLat, userLon, job, locationText),
            promptVersion: job.scrapedEmployer?.promptVersion?.trim() || '1.0',
            aiPrompt: job.scrapedEmployer?.aiPrompt,
            aiCacheKey: buildJobAiLookupKey(job),
          }
          : undefined,
      } satisfies RankedJobWrapper
    })
  // Résumé scores relative to the search's best match (resumeStretch.ts); before the pay estimates, which go highest first.
  if (resumeStretch === 'search') stretchResumeScores(unsortedWrappers, resumeText, resumeWeightOf(searchPayload.scoreWeights))
  else applyResumeStretch(unsortedWrappers, rememberedStretch(resumeText), resumeWeightOf(searchPayload.scoreWeights))
  if (salaryWeight > 0) addSalaryToTotals(unsortedWrappers, salaryWeight, salaryModelOf(searchPayload.salaryModel))
  const weights = searchPayload.scoreWeights
  const weightSum = resumeWeightOf(weights) + impactWeightOf(weights) + locationWeightOf(weights) + freshWeightOf(weights)
    + auditWeightOf(weights) + qualityOfLifeWeightOf(weights) + salaryWeight
  const knownSalaries = salaryWeight > 0
    ? unsortedWrappers.map((wrapper) => wrapper.scores.salary).filter((score): score is number => typeof score === 'number').sort((a, b) => a - b)
    : []
  const medianSalary = knownSalaries.length > 0 ? knownSalaries[Math.floor(knownSalaries.length / 2)] : 0.5
  for (const wrapper of unsortedWrappers) {
    (wrapper as RankedJobWrapper).totalNormalized = weightSum > 0 ? Math.max(0, Math.min(1, wrapper.totalScore / weightSum)) : 0
    // The same sum, part by part, for the job tray's total popover.
    const scores = wrapper.scores
    const parts: NonNullable<RankedJobWrapper['totalParts']>['parts'] = [
      { key: 'resume', score: scores.resume ?? 0, weight: resumeWeightOf(weights) },
      { key: 'impact', score: scores.impact ?? 0, weight: impactWeightOf(weights) },
      { key: 'qualityOfLife', score: scores.qualityOfLife ?? 0, weight: qualityOfLifeWeightOf(weights) },
      { key: 'location', score: scores.location ?? 0, weight: locationWeightOf(weights) },
      { key: 'fresh', score: scores.fresh ?? 0, weight: freshWeightOf(weights) },
      { key: 'audit', score: scores.audit ?? 0, weight: auditWeightOf(weights) },
    ]
    if (salaryWeight > 0) {
      parts.push(typeof scores.salary === 'number'
        ? { key: 'salary', score: scores.salary, weight: salaryWeight }
        : { key: 'salary', score: medianSalary, weight: salaryWeight, assumed: true })
    }
    const bonus = wrapper.job.source === 'AddedByUser'
      ? Math.max(0.45, Number.isFinite(wrapper.job.audit_number) ? Number(wrapper.job.audit_number) / 100 : 0.45)
      : 0
    ;(wrapper as RankedJobWrapper).totalParts = { parts, ...(bonus ? { bonus } : {}) }
  }
  const scoreTotalMs = performance.now() - scoreMapStart
  clearActiveOperation('search:score')

  const scoreSortStart = performance.now()
  setActiveOperation(`search:sort (${unsortedWrappers.length} wrappers)`)
  const rankedWrappers = unsortedWrappers.sort((a, b) => b.totalScore - a.totalScore)
  const scoreSortMs = performance.now() - scoreSortStart
  clearActiveOperation('search:sort')
  const scoreRankMs = performance.now() - scoreRankStart

  const userRatingSortStart = performance.now()
  setActiveOperation('search:ratingSort')
  const sortedByUserRatingWrappers = userRatingMode === 'none'
    ? rankedWrappers
    : rankedWrappers
      .map((wrapper, originalIndex) => {
        const userRating = getEffectiveUserRating(wrapper.job, companyRatingMap)

        return {
          wrapper,
          originalIndex,
          userRating,
        }
      })
      .sort((a, b) => {
        const aHasRating = a.userRating !== null
        const bHasRating = b.userRating !== null

        if (aHasRating !== bHasRating) {
          return aHasRating ? -1 : 1
        }

        if (aHasRating && bHasRating) {
          if (a.userRating !== b.userRating) {
            return Number(b.userRating) - Number(a.userRating)
          }

          return a.originalIndex - b.originalIndex
        }

        return a.originalIndex - b.originalIndex
      })
      .map((entry) => entry.wrapper)
  const userRatingSortMs = performance.now() - userRatingSortStart
  clearActiveOperation('search:ratingSort')

  const prioritizedCategory = isEmployerImpactCategory(searchPayload.prioritizedEmployerImpactCategory)
    ? searchPayload.prioritizedEmployerImpactCategory
    : null
  // employerImpactCategories is ordered primary, secondary, tertiary — lower slot index ranks higher.
  const badgeSlotRank = (wrapper: RankedJobWrapper, category: EmployerImpactCategory): number => {
    const slotIndex = (wrapper.employerImpactCategories ?? []).indexOf(category)
    return slotIndex === -1 ? Number.POSITIVE_INFINITY : slotIndex
  }
  const badgePrioritizedWrappers = prioritizedCategory
    ? [...sortedByUserRatingWrappers].sort((a, b) => badgeSlotRank(a, prioritizedCategory) - badgeSlotRank(b, prioritizedCategory))
    : sortedByUserRatingWrappers

  // Jobs matching more of the query's words come first, ahead of AI scores and cause priority: exact
  // title words first, then title words by stem, then words anywhere. The order above only breaks
  // ties (the sort is stable).
  const noMatches: QueryMatchCounts = { matchedTerms: 0, matchedTitleTerms: 0, matchedExactTitleTerms: 0 }
  const matchInfoOf = (wrapper: RankedJobWrapper) => queryMatchInfo?.get(wrapper.job) ?? noMatches
  const queryMatchOrderedWrappers = queryMatchInfo
    ? [...badgePrioritizedWrappers].sort((a, b) => {
      const left = matchInfoOf(a)
      const right = matchInfoOf(b)
      return right.matchedExactTitleTerms - left.matchedExactTitleTerms
        || right.matchedTitleTerms - left.matchedTitleTerms
        || right.matchedTerms - left.matchedTerms
    })
    : badgePrioritizedWrappers

  return {
    sortedByUserRatingWrappers: queryMatchOrderedWrappers,
    scoringTimings,
    scoreTotalMs,
    scoreSortMs,
    scoreRankMs,
    userRatingSortMs,
  }
}
