// The weights a search total counts, each the built-in base times the visitor's multiplier. The numbers live in ONE shared file
// (server/src/shared/scoreMultipliers.ts, which the client imports too): resume x2, impact x1, quality of life x1, fresh x1,
// org health x1 (the owner, 2026-12-12). The env override RESUME_WEIGHT_FACTOR is gone so the server can never differ from the client.
import { BASE_MULTIPLIERS, DEFAULT_USER_MULTIPLIERS, effectiveMultiplier } from '../../shared/scoreMultipliers.js'

/** The résumé's multiplier when a search doesn't send one (the client's default too). */
export const DEFAULT_RESUME_WEIGHT = DEFAULT_USER_MULTIPLIERS.resume
/** Every résumé weight counts this many times over, unshown. */
export const RESUME_WEIGHT_FACTOR = BASE_MULTIPLIERS.resume

/** The weight the résumé counts in a total: the search's (or the default) times its base. */
export function resumeWeightOf(weights: { resume?: number } | undefined): number {
  return effectiveMultiplier('resume', weights?.resume)
}

/** The weight freshness counts in a total. */
export function freshWeightOf(weights: { fresh?: number } | undefined): number {
  return effectiveMultiplier('fresh', weights?.fresh)
}

/** The weight impact counts in a total. */
export function impactWeightOf(weights: { impact?: number } | undefined): number {
  return effectiveMultiplier('impact', weights?.impact)
}

/** The weight quality of life counts in a total. */
export function qualityOfLifeWeightOf(weights: { qualityOfLife?: number } | undefined): number {
  return effectiveMultiplier('qualityOfLife', weights?.qualityOfLife)
}

/** The weight org health counts in a total. */
export function auditWeightOf(weights: { audit?: number } | undefined): number {
  return effectiveMultiplier('audit', weights?.audit)
}
