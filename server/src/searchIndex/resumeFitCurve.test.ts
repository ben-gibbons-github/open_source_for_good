import { describe, expect, it } from 'vitest'
import { fitCurve } from './indexedResumeScore.js'

describe('the résumé score cuts weak fits hard (2026-10-17)', () => {
  it('is 0 under the floor, 1 from the full fit, linear and in the same order between', () => {
    expect(fitCurve(0)).toBe(0)
    expect(fitCurve(0.3)).toBe(0)
    expect(fitCurve(0.55)).toBeCloseTo(0.5)
    expect(fitCurve(0.8)).toBe(1)
    expect(fitCurve(0.95)).toBe(1)
    expect(fitCurve(0.6)).toBeGreaterThan(fitCurve(0.5))
  })
})
