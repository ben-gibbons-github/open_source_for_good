/**
 * The ONE source of the search score's multipliers, shared by the server (ranking, metrics, employer scoring) and the
 * client (the Prioritize bubbles' defaults and saved settings): the client imports this file by relative path
 * (client/src/scoreWeightDefaults.ts), so there is nothing to keep in step. It has no imports on purpose.
 *
 * (the owner, 2026-12-12): a job's total is  sum( score x BASE x USER )  where
 *   BASE  is built in and never shown: resume x2, impact x1, quality of life x1, fresh x1, location x2, salary x0.5
 *         (org health x1 too: the silent per-score "layer" factors that made org 1.3x, impact 1.17x and QoL 0.52x are gone);
 *   USER  is the multiplier the visitor picks on a Prioritize bubble (0, 0.5, 1, 2, 3, 4, 6), 1 for every score by default,
 *         salary included (it was 0.5 before: the 0.5 now lives in BASE, so a default visitor still gets 0.5 x 1).
 * The two stack: a visitor who picks 2x on salary gets 0.5 x 2 = 1.
 */
export type MultiplierKey = 'resume' | 'impact' | 'qualityOfLife' | 'fresh' | 'location' | 'audit' | 'salary'

/** Built in, unshown, applied to every search. */
export const BASE_MULTIPLIERS: Readonly<Record<MultiplierKey, number>> = {
  resume: 2,
  impact: 1,
  qualityOfLife: 1,
  fresh: 1,
  location: 2,
  audit: 1,
  salary: 0.5,
}

/** What a visitor's bubble holds until they pick another: 1x, for every score. */
export const DEFAULT_USER_MULTIPLIERS: Readonly<Record<MultiplierKey, number>> = {
  resume: 1,
  impact: 1,
  qualityOfLife: 1,
  fresh: 1,
  location: 1,
  audit: 1,
  salary: 1,
}

/** The weight one score counts in a total: the built-in base times the visitor's multiplier (the default when none is given). */
export function effectiveMultiplier(key: MultiplierKey, userMultiplier?: number): number {
  const user = typeof userMultiplier === 'number' && Number.isFinite(userMultiplier) ? Math.max(0, userMultiplier) : DEFAULT_USER_MULTIPLIERS[key]
  return BASE_MULTIPLIERS[key] * user
}
