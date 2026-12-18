import { auditWeightOf, freshWeightOf, impactWeightOf, locationWeightOf, qualityOfLifeWeightOf, resumeWeightOf, salaryWeightOf } from './resumeWeight.js'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'
import { employerHasSummary, type EmployerSummaryField } from '../../scraping/core/EmployerNameAlias.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { citedSources, reviewLinks, summaryProvenance, withoutBlockedCitations } from '../scorecard/EmployerScorecardStore.js'
import type { JobAiPayload, RankedJobWrapper, ScoreWeights, SearchAiCoverage, SearchScoreBucket } from '../SearchInterfaces.js'
import { meetsMinimumPromptVersion } from '../../scraping/core/PromptVersionGate.js'
import { hidesRedFlagEmployers, redFlagsOf } from '../scorecard/RedFlagHiding.js'
import { scoredByOf } from '../scorecard/ScoredWith.js'
import { devReaderGradeOf } from '../scorecard/DevReaderGrades.js'

function toPercent(part: number, total: number): number {
  if (total <= 0) {
    return 0
  }
  return Number(((part / total) * 100).toFixed(1))
}

export function buildJobAiPayload(job: ScrapedJob): JobAiPayload | undefined {
  const employer = job.scrapedEmployer
  if (!employer) {
    return undefined
  }

  // Answers from a prompt older than COMPANY_AI_MIN_PROMPT_VERSION aren't shown (PromptVersionGate.ts).
  const current = meetsMinimumPromptVersion(employer)
  const auditSummary = current ? withoutBlockedCitations(employer.name, String(employer.ai_summary ?? '').trim()) : ''
  const auditRedFlagSummary = current ? withoutBlockedCitations(employer.name, String(employer.ai_red_flag_summary ?? '').trim()) : ''
  const impactSummary = current ? withoutBlockedCitations(employer.name, String(employer.ai_impact_summary ?? '').trim()) : ''
  const qualityOfLifeSummary = current ? withoutBlockedCitations(employer.name, String(employer.employeeQualityOfLifeSummary ?? '').trim()) : ''
  // Score-only records (search ranking) carry no texts but know which exist; returned pages get the texts.
  const hasSummary = (field: EmployerSummaryField) => current && employerHasSummary(employer, field)

  const effectiveScores = getEffectiveUnifiedCompanyAiScores(employer)
  const auditScore = Number(effectiveScores.auditScore)
  const redFlagScore = Number(effectiveScores.redFlagScore)
  const impactScore = Number(effectiveScores.impactScore)
  const qualityOfLifeScore = Number(effectiveScores.qualityOfLifeScore)
  const sources = citedSources(employer.name, [auditSummary, impactSummary, qualityOfLifeSummary])
  const provenance = summaryProvenance(employer.name, [auditSummary, impactSummary, qualityOfLifeSummary])
  // Its pages on review sites that research found, for the job window's "read more" links (only with summaries: no extra read).
  const links = provenance ? reviewLinks(employer.name) : undefined

  // Dev mode marks what the live site leaves out (RedFlagHiding.ts), so the rule's effect can be seen before it ships.
  const liveSiteHidden = hidesRedFlagEmployers() ? [] : redFlagsOf(employer.name)
  // Dev mode also says who wrote its answer and when (the owner, 2026-10-10).
  const scoredBy = hidesRedFlagEmployers() ? undefined : scoredByOf(employer.name)
  // Dev mode also shows the blind readers' averaged grades beside the scores (the owner, 2026-10-15).
  const readerGrade = devReaderGradeOf(employer.name)

  return {
    ...(sources ? { sources } : {}),
    ...(provenance ?? {}),
    ...(links ? { reviewLinks: links } : {}),
    ...(liveSiteHidden.length > 0 ? { liveSiteHidden } : {}),
    ...(readerGrade ? { readerGrade } : {}),
    ...(scoredBy ? { scoredBy } : {}),
    audit: {
      hasData:
        hasSummary('ai_summary') ||
        hasSummary('ai_red_flag_summary') ||
        Number.isFinite(auditScore) && auditScore > 0 ||
        Number.isFinite(redFlagScore) && redFlagScore > 0,
      score: Number.isFinite(auditScore) ? auditScore : 0,
      redFlagScore: Number.isFinite(redFlagScore) ? redFlagScore : 0,
      summary: auditSummary,
      redFlagSummary: auditRedFlagSummary,
    },
    impact: {
      hasData: hasSummary('ai_impact_summary') || (Number.isFinite(impactScore) && impactScore > 0),
      score: Number.isFinite(impactScore) ? impactScore : 0,
      summary: impactSummary,
    },
    qualityOfLife: {
      hasData: hasSummary('employeeQualityOfLifeSummary') || (Number.isFinite(qualityOfLifeScore) && qualityOfLifeScore > 0),
      score: Number.isFinite(qualityOfLifeScore) ? qualityOfLifeScore : 0,
      summary: qualityOfLifeSummary,
    },
  }
}

export function buildSearchAiCoverage(wrappers: RankedJobWrapper[]): SearchAiCoverage {
  const totalMatched = wrappers.length
  const auditCount = wrappers.filter((wrapper) => wrapper.aiPayload?.audit?.hasData === true).length
  const impactCount = wrappers.filter((wrapper) => wrapper.aiPayload?.impact?.hasData === true).length
  const qualityOfLifeCount = wrappers.filter((wrapper) => wrapper.aiPayload?.qualityOfLife?.hasData === true).length
  const geocodedCount = wrappers.filter((wrapper) => {
    const lat = Number(wrapper.job.location_lat)
    const lon = Number(wrapper.job.location_lon)
    return Number.isFinite(lat) && Number.isFinite(lon)
  }).length

  return {
    auditPercent: toPercent(auditCount, totalMatched),
    impactPercent: toPercent(impactCount, totalMatched),
    qualityOfLifePercent: toPercent(qualityOfLifeCount, totalMatched),
    geocodedPercent: toPercent(geocodedCount, totalMatched),
    totalMatched,
  }
}

export function buildScoreDistribution(
  wrappers: RankedJobWrapper[],
  scoreWeights?: ScoreWeights,
): SearchScoreBucket[] {
  const buckets = new Map<number, number>()
  // The same sum the ranking totals (ranking.ts), from the one shared base (server/src/shared/scoreMultipliers.ts); a search that
  // sends no weights counts every score at the default multiplier and leaves salary out: 2 + 1 + 2 + 1 + 1 + 1 = 8.
  const sumOfWeights = resumeWeightOf(scoreWeights)
    + impactWeightOf(scoreWeights)
    + locationWeightOf(scoreWeights)
    + freshWeightOf(scoreWeights)
    + auditWeightOf(scoreWeights)
    + qualityOfLifeWeightOf(scoreWeights)
    + salaryWeightOf(scoreWeights)

  for (const wrapper of wrappers) {
    const totalScore = Number(wrapper.totalScore ?? 0)
    const scorePercent = sumOfWeights > 0
      ? Math.max(0, Math.min(100, (totalScore / sumOfWeights) * 100))
      : 0
    if (!Number.isFinite(scorePercent)) {
      continue
    }
    const bucketStart = Math.floor(scorePercent)
    buckets.set(bucketStart, (buckets.get(bucketStart) ?? 0) + 1)
  }

  return Array.from(buckets.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([start, count]) => ({
      start,
      end: start,
      count,
    }))
}
