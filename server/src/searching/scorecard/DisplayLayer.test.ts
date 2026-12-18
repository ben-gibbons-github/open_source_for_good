import { afterEach, describe, expect, it } from 'vitest'
import { displayScore, resetDisplayLayerForTesting, throughKnots } from './DisplayLayer.js'

const KNOTS: Array<[number, number]> = [[40, 50], [56, 75], [66, 93]]

describe('display layer', () => {
  afterEach(() => resetDisplayLayerForTesting())
  it('maps between knots in straight lines, slope 1 past the ends, clamped', () => {
    expect(throughKnots(56, KNOTS)).toBe(75)
    expect(throughKnots(48, KNOTS)).toBeCloseTo(62.5)
    expect(throughKnots(30, KNOTS)).toBe(40)
    expect(throughKnots(70, KNOTS)).toBe(97)
    expect(throughKnots(80, KNOTS)).toBe(100)
  })
  it('keeps the order of scores and leaves 0 (no score) alone', () => {
    const shown = [0, 20, 41, 50, 56, 60, 66, 90].map((value) => throughKnots(value, KNOTS))
    expect(shown[0]).toBe(0)
    for (let i = 2; i < shown.length; i += 1) expect(shown[i]).toBeGreaterThanOrEqual(shown[i - 1])
  })
  it('reads the file, and passes a score through when the layer has none for it', () => {
    resetDisplayLayerForTesting({ audit: KNOTS })
    expect(displayScore('audit', 56)).toBe(75)
    expect(displayScore('qualityOfLife', 56)).toBe(56)
  })
})
