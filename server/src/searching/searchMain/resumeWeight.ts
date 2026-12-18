// The weights a search total counts, each the built-in base times the visitor's multiplier. The numbers live in ONE shared file
// (server/src/shared/scoreMultipliers.ts, which the client imports too): resume x2, impact x1, quality of life x1, fresh x1,
// location x2, salary x0.5, org health x1 (the owner, 2026-12-12). The env overrides RESUME_WEIGHT_FACTOR and
// LOCATION_WEIGHT_FACTOR are gone so the server can never differ from the client.
import { BASE_MULTIPLIERS, DEFAULT_USER_MULTIPLIERS, effectiveMultiplier } from '../../shared/scoreMultipliers.js'

/** The résumé's multiplier when a search doesn't send one (the client's default too). */
export const DEFAULT_RESUME_WEIGHT = DEFAULT_USER_MULTIPLIERS.resume
/** Every résumé weight counts this many times over, unshown. */
export const RESUME_WEIGHT_FACTOR = BASE_MULTIPLIERS.resume
/** Every location weight counts this many times over, unshown. */
export const LOCATION_WEIGHT_FACTOR = BASE_MULTIPLIERS.location

/** The weight the résumé counts in a total: the search's (or the default) times its base. */
export function resumeWeightOf(weights: { resume?: number } | undefined): number {
  return effectiveMultiplier('resume', weights?.resume)
}

/** The weight the location counts in a total: the search's (or the default) times its base. */
export function locationWeightOf(weights: { location?: number } | undefined): number {
  return effectiveMultiplier('location', weights?.location)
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

/**
 * The weight salary counts in a total: its base (x0.5) times the visitor's multiplier. A search that sends no salary multiplier
 * does not weigh salary at all (0), as before (2026-10-15: pay counts only when the search weighs it); the client always sends one,
 * 1x by default, so a default visitor gets 0.5 x 1.
 */
export function salaryWeightOf(weights: { salary?: number } | undefined): number {
  const given = Number(weights?.salary)
  if (weights?.salary === undefined || !Number.isFinite(given)) return 0
  return BASE_MULTIPLIERS.salary * Math.max(0, given)
}
