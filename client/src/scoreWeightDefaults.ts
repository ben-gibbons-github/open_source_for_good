// The score weights' sliders (in order, with their labels) and their defaults, shared by ScoreWeightSliders and the search
// bar's modifier chips (App.tsx).
import type { ScoreWeights } from './ScoreWeightSliders'
import { ORG_HEALTH } from './scoreNames'
import { DEFAULT_USER_MULTIPLIERS } from '../../server/src/shared/scoreMultipliers'

export const SLIDERS: { key: keyof ScoreWeights; label: string }[] = [
  { key: 'resume',   label: 'Resume' },
  { key: 'impact',   label: 'Impact' },
  { key: 'location', label: 'Location' },
  { key: 'fresh',    label: 'Fresh' },
  { key: 'audit',    label: ORG_HEALTH },
  { key: 'qualityOfLife', label: 'Quality of Life' },
  { key: 'salary', label: 'Salary' },
]

// The visitor's multipliers: 1x for every score, salary included (the owner, 2026-12-12). The built-in bases (resume x2, impact x1, quality of
// life x1, fresh x1, location x2, salary x0.5, org x1) live in the one file the server reads too, server/src/shared/scoreMultipliers.ts, and stack
// on top: a default visitor's salary counts 0.5 x 1. Saved settings that held the old salary default (0.5) read as the new one (ClientSaveLoad.ts, WEIGHTS_VERSION 5).
export const DEFAULT_SCORE_WEIGHTS: ScoreWeights = { ...DEFAULT_USER_MULTIPLIERS }
