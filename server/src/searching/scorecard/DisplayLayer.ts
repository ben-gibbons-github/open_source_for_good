import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { scorecardConfigDir } from './CompanyScorecard.js'

// The scores visitors see, levelled (2026-10-17, the owner: "The scores we show to the users are unbalanced. Impact is
// much higher than QoL or Org Health ... keep those underlying scores so we can keep using them for the score balancing vs
// vibe ... pipeline, and then create a top layer that re-weights QoL & Org health up globally only on the server").
// prompts/company_ai_v8/display_layer.json maps Org Health and QoL onto Impact's distribution by percentile
// (python/experiments/tools/fit_display_layer.py): each employer keeps its rank within each score, only the levels move.
// Applied where scores are shown and ranked (getEffectiveUnifiedCompanyAiScores); the scorecard's own scores, the live
// site's score floor (RedFlagHiding.ts), the index's score levels and the pipeline's tools read the underlying scores.
// Off with SCORE_DISPLAY_LAYER=false.

export type DisplayScoreName = 'audit' | 'qualityOfLife'

interface DisplayLayerFile { audit?: Array<[number, number]>; qualityOfLife?: Array<[number, number]> }

let loaded: DisplayLayerFile | null | undefined

function layer(): DisplayLayerFile | null {
  if (loaded !== undefined) return loaded
  try {
    const file = path.join(scorecardConfigDir(), 'display_layer.json')
    loaded = existsSync(file) ? (JSON.parse(readFileSync(file, 'utf8')) as DisplayLayerFile) : null
  } catch {
    loaded = null
  }
  return loaded
}

export function isDisplayLayerEnabled(): boolean {
  return process.env.SCORE_DISPLAY_LAYER?.trim().toLowerCase() !== 'false'
}

/** A score (0-100) through knots: straight lines between them, slope 1 past either end, clamped to 0-100. */
export function throughKnots(value: number, knots: ReadonlyArray<readonly [number, number]>): number {
  if (!(value > 0) || knots.length === 0) return value
  let shown: number
  if (value <= knots[0][0]) shown = knots[0][1] - (knots[0][0] - value)
  else if (value >= knots[knots.length - 1][0]) shown = knots[knots.length - 1][1] + (value - knots[knots.length - 1][0])
  else {
    let i = 1
    while (knots[i][0] < value) i += 1
    const [x0, y0] = knots[i - 1]
    const [x1, y1] = knots[i]
    shown = y0 + ((value - x0) * (y1 - y0)) / (x1 - x0)
  }
  return Math.max(0, Math.min(100, shown))
}

/** The score shown for `name` (0-100), from its underlying score; unchanged when the layer is off or has no knots. */
export function displayScore(name: DisplayScoreName, value: number): number {
  if (!isDisplayLayerEnabled()) return value
  const knots = layer()?.[name]
  return knots ? Math.round(throughKnots(value, knots)) : value
}

/** For tests: the file read again. */
export function resetDisplayLayerForTesting(file?: DisplayLayerFile | null): void {
  loaded = file === undefined ? undefined : file
}
