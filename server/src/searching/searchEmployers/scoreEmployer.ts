import { auditWeightOf, impactWeightOf, qualityOfLifeWeightOf } from '../searchMain/resumeWeight.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { citedSources, reviewLinks, summaryProvenance, withoutBlockedCitations } from '../scorecard/EmployerScorecardStore.js'
import { hidesRedFlagEmployers, redFlagsOf } from '../scorecard/RedFlagHiding.js'
import { scoredByOf } from '../scorecard/ScoredWith.js'
import { devReaderGradeOf } from '../scorecard/DevReaderGrades.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { getEmployerBadgeEligibility } from '../../utils/EmployerBadgeEligibility.js'
import type { EmployerRecord, RankedEmployerWrapper } from './EmployerSearchInterfaces.js'
import type { ScoreWeights } from '../SearchInterfaces.js'
import { meetsMinimumPromptVersion } from '../../scraping/core/PromptVersionGate.js'

const SAMPLE_JOB_TITLE_LIMIT = 3

function clamp01(value: number): number {
  if (!Number.isFinite(value)) {
    return 0
  }
  return Math.max(0, Math.min(1, value))
}

/**
 * An employer's scores (0-1) and its total under the weights: what a search ranks by. Only numbers, so a broad query
 * can rank hundreds of thousands of companies before building the page's results (scoreEmployer): ranking 322,797 matches
 * with whole results took 2.5-5 s cold (2026-10-07, python/experiments/tools/company_search_profile.mts).
 */
export function employerScores(
  record: EmployerRecord,
  scoreWeights?: ScoreWeights,
): { impact: number; qualityOfLife: number; audit: number; totalScore: number; effectiveScores: ReturnType<typeof getEffectiveUnifiedCompanyAiScores> } {
  const effectiveScores = getEffectiveUnifiedCompanyAiScores(record.employer)
  const impact = clamp01(effectiveScores.impactScore / 100)
  const qualityOfLife = effectiveScores.qualityOfLifeScore ? clamp01(effectiveScores.qualityOfLifeScore / 100) : 0
  const audit = clamp01(effectiveScores.auditScore / 100)

  const weights = {
    impact: impactWeightOf(scoreWeights),
    qualityOfLife: qualityOfLifeWeightOf(scoreWeights),
    audit: auditWeightOf(scoreWeights),
  }
  const weightTotal = weights.impact + weights.qualityOfLife + weights.audit
  const totalScore = weightTotal > 0
    ? (impact * weights.impact
      + qualityOfLife * weights.qualityOfLife
      + audit * weights.audit) / weightTotal
    : 0
  return { impact, qualityOfLife, audit, totalScore, effectiveScores }
}

export function scoreEmployer(
  record: EmployerRecord,
  scoreWeights?: ScoreWeights,
): RankedEmployerWrapper {
  const { impact, qualityOfLife, audit, totalScore, effectiveScores } = employerScores(record, scoreWeights)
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
      jobCount: record.summary?.jobCount ?? record.jobs.length,
      sampleJobTitles: record.summary?.sampleJobTitles ?? Array.from(
        new Set(record.jobs.map((job) => String(job.name ?? '').trim()).filter(Boolean)),
      ).slice(0, SAMPLE_JOB_TITLE_LIMIT),
    },
    scores: { impact, qualityOfLife, audit },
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
 * What only the page of employers sent carries: the sources their summaries cite.
 */
export async function withPageDetails(wrapper: RankedEmployerWrapper, _jobs?: readonly ScrapedJob[]): Promise<RankedEmployerWrapper> {
  const cited = withCitedSources(wrapper)
  return cited
}
