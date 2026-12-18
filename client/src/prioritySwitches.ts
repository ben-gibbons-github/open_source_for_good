// The "Prioritize" switches' definitions (PriorityToggles.tsx), shared with the search bar's tags (App.tsx): a switch is
// on while the mean of its weights is over 0.5; one whose state differs from the defaults shows as its own tag.
import type { ScoreWeights } from './ScoreWeightSliders'
import { DEFAULT_SCORE_WEIGHTS, SLIDERS } from './scoreWeightDefaults'
import { ORG_HEALTH } from './scoreNames'

export type PrioritySwitchId = 'impact' | 'match' | 'near' | 'fresh' | 'org' | 'orgHealth' | 'qol' | 'salary'

export interface PrioritySwitch { id: PrioritySwitchId; keys: Array<keyof ScoreWeights>; label: string; title: string }

// In reading order of the 3-column grid; high salary sits bottom right (the owner, 2026-10-15).
export const PRIORITY_SWITCHES: PrioritySwitch[] = [
  { id: 'impact', keys: ['impact'], label: 'High impact roles', title: 'Impact weight' },
  { id: 'match', keys: ['resume'], label: 'Match resume', title: 'Resume match weight' },
  { id: 'near', keys: ['location'], label: 'Nearby roles', title: 'Location weight' },
  { id: 'fresh', keys: ['fresh'], label: 'Fresh postings', title: 'Freshness weight' },
  { id: 'org', keys: ['audit', 'qualityOfLife'], label: 'High quality organization', title: `${ORG_HEALTH} and Quality of Life weights` },
  { id: 'salary', keys: ['salary'], label: 'High salary', title: 'Salary weight' },
]

export const PRIORITY_ON_ABOVE = 0.5

// 2026-10-16 (the owner: "for QOL and org health have one for each, but if the two values are the same, you can unify them
// into one high quality org bubble"): the Prioritize grid shows Org Health and Quality of Life apart while they differ.
export const ORG_HEALTH_SWITCH: PrioritySwitch = { id: 'orgHealth', keys: ['audit'], label: ORG_HEALTH, title: `${ORG_HEALTH} weight` }
export const QOL_SWITCH: PrioritySwitch = { id: 'qol', keys: ['qualityOfLife'], label: 'Quality of life', title: 'Quality of Life weight' }

/** The bubbles to show for these weights: the high quality organization bubble, or its two halves while they differ. */
export function prioritySwitchesFor(weights: ScoreWeights): PrioritySwitch[] {
  if (weights.audit === weights.qualityOfLife) return PRIORITY_SWITCHES
  return PRIORITY_SWITCHES.flatMap((entry) => (entry.id === 'org' ? [ORG_HEALTH_SWITCH, QOL_SWITCH] : [entry]))
}

export const priorityWeight = (weights: ScoreWeights, keys: Array<keyof ScoreWeights>) =>
  keys.reduce((sum, key) => sum + weights[key], 0) / keys.length

export const isPriorityOn = (weights: ScoreWeights, entry: PrioritySwitch) => priorityWeight(weights, entry.keys) > PRIORITY_ON_ABOVE

/** The switches whose state differs from the default weights' (salary off, the rest on). */
export const changedPriorities = (weights: ScoreWeights) =>
  PRIORITY_SWITCHES.filter((entry) => isPriorityOn(weights, entry) !== isPriorityOn(DEFAULT_SCORE_WEIGHTS, entry))

// The search bar's weight tags. 2026-10-15: one tag a changed weight; 2026-10-17 (the owner: "change the names back to the
// names of their scoring categories ... If multiple weights are changed, name it 'weights' (instead of one bubble for each
// weight)"): one changed weight is a tag named as its score (SLIDERS' labels: "Impact", "Fresh"), with its level; two or
// more are one "Weights" tag.
export interface WeightTag { id: string; label: string; keys: Array<keyof ScoreWeights>; level?: number }

export function weightTags(weights: ScoreWeights, keys: Array<keyof ScoreWeights>): WeightTag[] {
  const changed = keys.filter((key) => weights[key] !== DEFAULT_SCORE_WEIGHTS[key])
  if (changed.length === 0) return []
  if (changed.length > 1) return [{ id: 'weights', label: 'Prioritize', keys: changed }]
  const key = changed[0]
  return [{ id: key, label: SLIDERS.find((slider) => slider.key === key)?.label ?? key, keys: [key], level: weights[key] }]
}
