import { auditWeightOf, impactWeightOf, locationWeightOf, qualityOfLifeWeightOf, salaryWeightOf } from '../searchMain/resumeWeight.js'
import { distanceScore } from '../searchDistance/distanceCurve.js'
import { haversineDistance } from '../searchDistance/haversineDistance.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { citedSources, reviewLinks, summaryProvenance, withoutBlockedCitations } from '../scorecard/EmployerScorecardStore.js'
import { hidesRedFlagEmployers, redFlagsOf } from '../scorecard/RedFlagHiding.js'
import { scoredByOf } from '../scorecard/ScoredWith.js'
import { devReaderGradeOf } from '../scorecard/DevReaderGrades.js'
import { cachedEmployerPayRange, sampleEmployerJobs } from '../../salary/EmployerPayRange.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { getEmployerBadgeEligibility } from '../../utils/EmployerBadgeEligibility.js'
import { isRemoteJob } from '../searchDistance/remote.js'
import type { EmployerRecord, RankedEmployerWrapper } from './EmployerSearchInterfaces.js'
import type { ScoreWeights } from '../SearchInterfaces.js'
import { meetsMinimumPromptVersion } from '../../scraping/core/PromptVersionGate.js'
import { isSalaryScoringEnabled, postedAnnualUsd, salaryScoreFromAnnualUsd } from '../../salary/SalaryScore.js'

const SAMPLE_JOB_TITLE_LIMIT = 3

function clamp01(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(1, value))
}

/**
 * Distance-based location score for an employer, 0–1. Simpler than the per-job version in
 * SearchDistance (no remote/country-penalty handling — "remote" is a per-job concept, not an
 * employer-wide one): straight haversine distance when both sides have coordinates, 0 otherwise.
 * This mirrors the same (100 - sqrt(km)) / 100 curve job search uses, so the numbers feel consistent
 * between the Discover and Companies tabs.
 */
export function calculateEmployerLocationScore(
  userLat: number | null,
  userLon: number | null,
  employerLat: number | null,
  employerLon: number | null,
): number {
  const hasUserCoords = userLat !== null && userLon !== null && Number.isFinite(userLat) && Number.isFinite(userLon)
  const hasEmployerCoords = employerLat !== null && employerLon !== null && Number.isFinite(employerLat) && Number.isFinite(employerLon)
  if (!hasUserCoords || !hasEmployerCoords) {
    return 0
  }

  const distanceKm = haversineDistance(userLat, userLon, employerLat, employerLon)
  return distanceScore(distanceKm)
}

/**
 * An employer's four scores (0-1) and its total under the weights: what a search ranks by. Only numbers, so a broad query
 * can rank hundreds of thousands of companies before building the page's results (scoreEmployer): ranking 322,797 matches
 * with whole results took 2.5-5 s cold (2026-10-07, python/experiments/tools/company_search_profile.mts).
 */
const postedSalaryScores = new WeakMap<EmployerRecord, { jobs: number; score: number | undefined }>()

/** The mean of an employer's posted pay as a 0-1 score, kept per record (worked out again when its job count changes). */
function postedSalaryScoreOf(record: EmployerRecord): number | undefined {
  const hit = postedSalaryScores.get(record)
  if (hit && hit.jobs === record.jobs.length) return hit.score
  const pays = record.jobs.map(postedAnnualUsd).filter((pay): pay is number => pay !== null)
  const score = pays.length > 0 ? salaryScoreFromAnnualUsd(pays.reduce((sum, pay) => sum + pay, 0) / pays.length) : undefined
  postedSalaryScores.set(record, { jobs: record.jobs.length, score })
  return score
}

export function employerScores(
  record: EmployerRecord,
  userLat: number | null,
  userLon: number | null,
  scoreWeights?: ScoreWeights,
): { impact: number; qualityOfLife: number; audit: number; location: number; salary?: number; totalScore: number; effectiveScores: ReturnType<typeof getEffectiveUnifiedCompanyAiScores> } {
  const effectiveScores = getEffectiveUnifiedCompanyAiScores(record.employer)
  const impact = clamp01(effectiveScores.impactScore / 100)
  const qualityOfLife = effectiveScores.qualityOfLifeScore ? clamp01(effectiveScores.qualityOfLifeScore / 100) : 0
  const audit = clamp01(effectiveScores.auditScore / 100)
  const location = calculateEmployerLocationScore(userLat, userLon, record.locationLat, record.locationLon)

  const weights = {
    impact: impactWeightOf(scoreWeights),
    qualityOfLife: qualityOfLifeWeightOf(scoreWeights),
    audit: auditWeightOf(scoreWeights),
    location: Math.max(0, locationWeightOf(scoreWeights)),
    // 2026-10-15: pay, from the mean of the employer's posted pay (SalaryScore.ts); 0 unless the search weighs it.
    salary: isSalaryScoringEnabled() ? salaryWeightOf(scoreWeights) : 0,
  }
  // 2026-10-16: worked out whether or not it is weighed (every salary hover shows it); an employer without posted pay leaves
  // salary out of its total instead of counting it as zero.
  const salary = isSalaryScoringEnabled() ? postedSalaryScoreOf(record) : undefined
  if (salary === undefined) weights.salary = 0
  const weightTotal = weights.impact + weights.qualityOfLife + weights.audit + weights.location + weights.salary
  const totalScore = weightTotal > 0
    ? (impact * weights.impact
      + qualityOfLife * weights.qualityOfLife
      + audit * weights.audit
      + location * weights.location
      + (salary ?? 0) * weights.salary) / weightTotal
    : 0
  return { impact, qualityOfLife, audit, location, ...(salary !== undefined ? { salary } : {}), totalScore, effectiveScores }
}

export function scoreEmployer(
  record: EmployerRecord,
  userLat: number | null,
  userLon: number | null,
  scoreWeights?: ScoreWeights,
): RankedEmployerWrapper {
  const { impact, qualityOfLife, audit, location, salary, totalScore, effectiveScores } = employerScores(record, userLat, userLon, scoreWeights)
  const badgeEligibility = getEmployerBadgeEligibility(record.employer)

  // Answers from a prompt older than COMPANY_AI_MIN_PROMPT_VERSION aren't shown (PromptVersionGate.ts).
  const current = meetsMinimumPromptVersion(record.employer)
  const auditSummary = (current ? withoutBlockedCitations(record.employer.name, String(record.employer.ai_summary ?? '').trim()) : '')
  const auditRedFlagSummary = (current ? withoutBlockedCitations(record.employer.name, String(record.employer.ai_red_flag_summary ?? '').trim()) : '')
  const impactSummary = (current ? withoutBlockedCitations(record.employer.name, String(record.employer.ai_impact_summary ?? '').trim()) : '')
  const qualityOfLifeSummary = (current ? withoutBlockedCitations(record.employer.name, String(record.employer.employeeQualityOfLifeSummary ?? '').trim()) : '')

  return {
    employer: {
      name: record.name,
      locationLabel: record.locationLabel,
      locationIsFallback: record.locationIsFallback,
      hasRemoteJobs: record.summary?.hasRemoteJobs ?? record.jobs.some(isRemoteJob),
      jobCount: record.summary?.jobCount ?? record.jobs.length,
      sampleJobTitles: record.summary?.sampleJobTitles ?? Array.from(
        new Set(record.jobs.map((job) => String(job.name ?? '').trim()).filter(Boolean)),
      ).slice(0, SAMPLE_JOB_TITLE_LIMIT),
    },
    scores: { impact, qualityOfLife, audit, location, ...(salary !== undefined ? { salary } : {}) },
    totalScore,
    aiPayload: {
      // Dev mode marks what the live site leaves out (RedFlagHiding.ts).
      ...(!hidesRedFlagEmployers() && redFlagsOf(record.name).length > 0 ? { liveSiteHidden: redFlagsOf(record.name) } : {}),
      // And who wrote its answer and when (the owner, 2026-10-10).
      ...(!hidesRedFlagEmployers() && scoredByOf(record.name) ? { scoredBy: scoredByOf(record.name) } : {}),
      ...(devReaderGradeOf(record.name) ? { readerGrade: devReaderGradeOf(record.name) } : {}),
      audit: {
        hasData: auditSummary.length > 0 || auditRedFlagSummary.length > 0 || effectiveScores.auditScore > 0 || effectiveScores.redFlagScore > 0,
        score: effectiveScores.auditScore,
        redFlagScore: effectiveScores.redFlagScore,
        summary: auditSummary,
        redFlagSummary: auditRedFlagSummary,
      },
      impact: {
        hasData: impactSummary.length > 0 || effectiveScores.impactScore > 0,
        score: effectiveScores.impactScore,
        summary: impactSummary,
      },
      qualityOfLife: {
        hasData: qualityOfLifeSummary.length > 0 || effectiveScores.qualityOfLifeScore > 0,
        score: effectiveScores.qualityOfLifeScore,
        summary: qualityOfLifeSummary,
      },
    },
    employerImpactCategories: record.employerImpactCategories,
    isEligibleForEmployerImpactBadges: badgeEligibility.eligible,
    employerImpactBadgeEligibilityReason: badgeEligibility.reason,
  }
}

/**
 * An employer result with the sources its summaries cite (for the citation popovers), when and by which prompt they were
 * written, and its pages on review sites its research found (the employer page's "Read more about this employer on"
 * links, the owner's ask 2026-10-06).
 */
export function withCitedSources(wrapper: RankedEmployerWrapper): RankedEmployerWrapper {
  const ai = wrapper.aiPayload
  if (!ai) return wrapper
  const summaries = [ai.audit.summary, ai.impact.summary, ai.qualityOfLife.summary]
  const sources = citedSources(wrapper.employer.name, summaries)
  const provenance = summaryProvenance(wrapper.employer.name, summaries)
  const links = provenance ? reviewLinks(wrapper.employer.name) : undefined
  return sources || provenance
    ? { ...wrapper, aiPayload: { ...ai, ...(sources ? { sources } : {}), ...(provenance ?? {}), ...(links ? { reviewLinks: links } : {}) } }
    : wrapper
}

/**
 * What only the page of employers sent carries: the sources their summaries cite, and the pay range of their jobs
 * (from `jobs` when the caller has them, else a sample from the search index).
 */
export async function withPageDetails(wrapper: RankedEmployerWrapper, jobs?: readonly ScrapedJob[]): Promise<RankedEmployerWrapper> {
  const cited = withCitedSources(wrapper)
  const payRange = await cachedEmployerPayRange(wrapper.employer.name, () => (jobs && jobs.length > 0 ? jobs : sampleEmployerJobs(wrapper.employer.name)))
  return payRange ? { ...cited, employer: { ...cited.employer, payRange } } : cited
}
