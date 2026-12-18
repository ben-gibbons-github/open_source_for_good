// The score weights' sliders (in order, with their labels) and their defaults, shared by ScoreWeightSliders and the search
// bar's modifier chips (App.tsx).
import type { ScoreWeights } from './ScoreWeightSliders'
import { ORG_HEALTH } from './scoreNames'
import { DEFAULT_USER_MULTIPLIERS } from '../../server/src/shared/scoreMultipliers'

export const SLIDERS: { key: keyof ScoreWeights; label: string }[] = [
  { key: 'resume',   label: 'Resume' },
  { key: 'impact',   label: 'Impact' },
  { key: 'fresh',    label: 'Fresh' },
  { key: 'audit',    label: ORG_HEALTH },
  { key: 'qualityOfLife', label: 'Quality of Life' },
]

// The visitor's multipliers: 1x for every score. The built-in bases (resume x2, impact x1, quality of life x1, fresh x1, org x1) live in the
// one file the server reads too, server/src/shared/scoreMultipliers.ts, and stack on top.
export const DEFAULT_SCORE_WEIGHTS: ScoreWeights = { ...DEFAULT_USER_MULTIPLIERS }
