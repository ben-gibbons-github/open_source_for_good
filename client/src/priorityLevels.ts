// The levels behind the Prioritize bubbles (PriorityBubbles.tsx): off is the weight's default; a ticked bubble picks one of these.
import type { ScoreWeights } from './ScoreWeightSliders'
import { DEFAULT_SCORE_WEIGHTS } from './scoreWeightDefaults'

type Key = keyof ScoreWeights

export const PRIORITY_OPTIONS = [0, 0.5, 1, 2, 3, 4, 6]      // 0x (round 12, 2026-12-11): the score counts for nothing in the total

/** A bubble is ticked while its weight differs from the normal one. */
export const isPrioritized = (key: Key, weight: number) => weight !== DEFAULT_SCORE_WEIGHTS[key]

export const toggledWeight = (key: Key, weight: number) => (isPrioritized(key, weight) ? DEFAULT_SCORE_WEIGHTS[key] : 2)

const nearestOption = (weight: number) =>
  PRIORITY_OPTIONS.reduce((best, option) => (Math.abs(option - weight) < Math.abs(best - weight) ? option : best))

/** Weights saved by the old sliders (quarters, off, over 6x) read as the nearest choice. */
export function snapScoreWeights(weights: ScoreWeights): ScoreWeights {
  const out = { ...weights }
  for (const key of Object.keys(DEFAULT_SCORE_WEIGHTS) as Key[]) {
    if (isPrioritized(key, weights[key])) out[key] = nearestOption(weights[key])
  }
  return out
}
