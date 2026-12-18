// The medal view's order (2026-10-25, the owner: "we show the highest impact medals at the top of the medal view"): the rule
// (MedalOrder.ts) on synthetic rows, and the tray payload the server sends (scorecardMatrix) on the live configuration.
import { describe, expect, it } from 'vitest'
import { earnsMedal, firstMisordered, orderedRows, topPoints, type OrderableRow } from './MedalOrder.js'
import { loadScorecardConfig, referenceAnswers, scorecardMatrix, SCORE_NAMES } from './CompanyScorecard.js'
import { getTypeQuestions } from './ScoreLayer.js'
import { listedTypes, sampleAnswersAll } from './MedalVisibility.js'

/** A row whose chosen level earns `medal` (0 = the Baseline, undefined = not a medal) at `points`; `tops` are its levels' points. */
const row = (key: string, points: number, tops: number[] = [points], label = key, medal: number | undefined = undefined): OrderableRow => ({
  key, label, points,
  options: tops.map((p, i) => ({ points: p, ...(i === 0 ? { chosen: true, medal } : {}) })),
})

describe('the medal view order (MedalOrder.ts)', () => {
  it('puts an earned medal first, then the highest points; the Baseline and findings after', () => {
    const ordered = orderedRows([
      row('finding', -2, [0, -2], 'finding', 0),
      row('baseline', 3, [0, 3], 'baseline', 0),
      row('gold', 4, [0, 4], 'gold', 3),
      row('bronze', 1, [0, 4], 'bronze', 1),
    ])
    expect(ordered.map((r) => r.key)).toEqual(['gold', 'bronze', 'baseline', 'finding'])
  })

  it('does not lift a Baseline above an earned medal, even one with fewer points (civic infrastructure, hospital, 2026-10-25)', () => {
    const ordered = orderedRows([row('baseline_more', 1.33, [0, 1.33], 'a', 0), row('silver_less', 0.22, [0, 0.5], 'b', 2)])
    expect(ordered.map((r) => r.key)).toEqual(['silver_less', 'baseline_more'])
    expect(earnsMedal(ordered[0])).toBe(true)
  })

  it('breaks a tie on points by the top points of the ladder, then the label, then the key', () => {
    const ordered = orderedRows([row('low_top', 2, [0, 2.5], 'x', 1), row('high_top', 2, [0, 9], 'x', 1), row('b', 2, [0, 9], 'Beta', 1), row('a', 2, [0, 9], 'Alpha', 1)])
    expect(ordered.map((r) => r.key)).toEqual(['a', 'b', 'high_top', 'low_top'])
  })

  it('treats points within rounding noise as a tie, and never changes its input', () => {
    const rows = [row('y', 1, [1], 'y', 1), row('x', 1 + 1e-12, [1], 'x', 1)]
    expect(orderedRows(rows).map((r) => r.key)).toEqual(['x', 'y'])
    expect(rows.map((r) => r.key)).toEqual(['y', 'x'])
    expect(topPoints({ options: [] })).toBe(0)
  })

  it('reports the first pair out of order, and none once ordered', () => {
    expect(firstMisordered([row('low', 1, [1], 'low', 1), row('high', 3, [3], 'high', 1)])?.map((r) => r.key)).toEqual(['low', 'high'])
    expect(firstMisordered(orderedRows([row('low', 1, [1], 'low', 1), row('high', 3, [3], 'high', 1)]))).toBeUndefined()
  })
})

describe('the tray payload is in the medal view order', () => {
  const config = loadScorecardConfig()
  const types = listedTypes(getTypeQuestions())

  it('every score tab of every organisation type is sorted, and sorting again changes nothing', () => {
    const misordered: string[] = []
    for (const type of types) {
      const matrix = scorecardMatrix(config, sampleAnswersAll(type))
      for (const score of SCORE_NAMES) {
        const pair = firstMisordered(matrix[score].rows)
        if (pair) misordered.push(`${type} ${score}: ${pair[0].key} before ${pair[1].key}`)
      }
    }
    expect(misordered.slice(0, 20)).toEqual([])
  }, 900_000)

  it('the reference answers are sorted too, with the highest Impact medal first', () => {
    const matrix = scorecardMatrix(config, referenceAnswers(config)!)
    for (const score of SCORE_NAMES) {
      expect(firstMisordered(matrix[score].rows), score).toBeUndefined()
      expect(orderedRows(matrix[score].rows).map((r) => r.key)).toEqual(matrix[score].rows.map((r) => r.key))
    }
    const top = matrix.impact.rows[0]
    expect(top.points).toBeGreaterThanOrEqual(matrix.impact.rows[1].points)
  })

  it('an earned medal comes before every medal the employer did not earn (the Baseline)', () => {
    const type = 'hospital_or_health_system'
    const impact = scorecardMatrix(config, sampleAnswersAll(type)).impact.rows
    const earned = (r: (typeof impact)[number]) => r.options.some((o) => o.chosen && o.medal !== undefined && o.medal > 0)
    const unearned = (r: (typeof impact)[number]) => r.options.some((o) => o.chosen && o.medal === 0)
    const lastEarned = Math.max(...impact.map((r, i) => (earned(r) ? i : -1)))
    const firstUnearned = Math.min(...impact.map((r, i) => (unearned(r) ? i : Infinity)))
    expect(lastEarned).toBeLessThan(firstUnearned)
  })
})
