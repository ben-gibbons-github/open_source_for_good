import type { ScrapedEmployer } from '../scraping/core/ScrapedEmployer.js'
import { getEffectiveUnifiedCompanyAiScores } from '../searching/SearchCompanyAiUnified.js'

/**
 * 9.126.0 (the owner, 2026-10-26: "Adopt it", on the staged bar with the same share of counted employers as before 9.124.0:
 * python/experiments/guardrails_batch3/bar_recalibration_counted.tsv): the badge bar on the user-facing scores, moved from 55 / 70.
 * The category tiles have their own bar (EmployerImpactCategoryStore.ts, IMPACT_TILE_MIN_*).
 */
export const IMPACT_BADGE_MIN_IMPACT_SCORE = 70.76
export const IMPACT_BADGE_MIN_AVERAGE_SCORE = 85.76

export interface EmployerBadgeEligibility {
  eligible: boolean
  reason: string
}

/** Employers must clear both an impact-score floor and an average-of-scores floor to unlock badges. */
export function getEmployerBadgeEligibility(employer: ScrapedEmployer | undefined | null): EmployerBadgeEligibility {
  if (!employer) {
    return { eligible: false, reason: 'No employer AI scores available' }
  }

  // 2026-10-26 (the owner: every surface shows the same scores): the bar reads the user-facing scores, as visitors see them
  // (the display layer on Org Health and QoL, the category balance on Impact; getEffectiveUnifiedCompanyAiScores).
  const shown = getEffectiveUnifiedCompanyAiScores(employer)
  const impactScore = shown.impactScore
  const auditScore = shown.auditScore
  const qolScore = shown.qualityOfLifeScore
  const averageScore = (impactScore + auditScore + qolScore) / 3
  const eligible = impactScore >= IMPACT_BADGE_MIN_IMPACT_SCORE
    && averageScore >= IMPACT_BADGE_MIN_AVERAGE_SCORE

  if (eligible) {
    return { eligible: true, reason: 'Eligible for employer impact badges' }
  }

  const failures: string[] = []
  if (impactScore < IMPACT_BADGE_MIN_IMPACT_SCORE) {
    failures.push(`Impact ${impactScore.toFixed(1)}/${IMPACT_BADGE_MIN_IMPACT_SCORE}`)
  }
  if (averageScore < IMPACT_BADGE_MIN_AVERAGE_SCORE) {
    failures.push(`Average ${averageScore.toFixed(1)}/${IMPACT_BADGE_MIN_AVERAGE_SCORE}`)
  }
  return { eligible: false, reason: `Badge bar not met: ${failures.join('; ')}` }
}

export function isEmployerEligibleForImpactBadge(employer: ScrapedEmployer | undefined | null): boolean {
  return getEmployerBadgeEligibility(employer).eligible
}
