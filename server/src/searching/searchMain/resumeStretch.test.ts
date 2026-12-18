import { beforeEach, describe, expect, it } from 'vitest'
import { applyResumeStretch, rememberedStretch, resetResumeStretchForTesting, stretchAllowed, stretchFor, stretchResumeScores, stretchScore } from './resumeStretch.js'

// The fit curve's defaults: 0 up to 0.3, 1 from 0.8 (indexedResumeScore.fitCurve).
const wrap = (resume: number, other = 1) => ({ scores: { resume }, totalScore: resume * 4 + other })
// A résumé of real length (the stretch needs 25+ meaningful words, 2026-10-17 night).
const CV = 'Payroll specialist with six years running weekly and biweekly multi-state payroll for hourly and salaried staff in seven states using ADP Workforce Now, auditing Kronos timecards, garnishments, benefit deductions, quarterly tax filings, year-end forms and general ledger reconciliation for a manufacturer.'

describe("résumé scores relative to the search's best match (2026-10-17)", () => {
  beforeEach(() => resetResumeStretchForTesting())

  it("lifts a search's best match to the full fit, keeping the order and the zeros", () => {
    const wrappers = [wrap(0.33), wrap(0.2), wrap(0.1), wrap(0)]
    const factor = stretchResumeScores(wrappers, CV, 4)
    expect(factor).toBeGreaterThan(1)
    expect(wrappers[0].scores.resume).toBeCloseTo(1, 6)
    const scores = wrappers.map((w) => w.scores.resume)
    expect([...scores].sort((a, b) => b - a)).toEqual(scores)
    expect(wrappers[3].scores.resume).toBe(0)
    // The total moves by the résumé part's change times its weight.
    expect(wrappers[0].totalScore).toBeCloseTo(4 + 1, 6)
  })

  it('leaves a search whose best match is already full alone, and caps the lift', () => {
    expect(stretchFor(1)).toBe(1)
    expect(stretchFor(0)).toBe(1)
    // A best match curved at 0.02 (0.31 before the curve) would need x2.6: capped at 2.
    expect(stretchFor(0.02)).toBe(2)
    expect(stretchScore(0.5, 1)).toBe(0.5)
  })

  it('remembers the factor per résumé for the job tray and single-job lookups', () => {
    const wrappers = [wrap(0.5), wrap(0.25)]
    const factor = stretchResumeScores(wrappers, `${CV} A`, 4)
    expect(rememberedStretch(`${CV} A`)).toBe(factor)
    expect(rememberedStretch(`${CV} B`)).toBe(1)
    const one = [wrap(0.25)]
    applyResumeStretch(one, rememberedStretch(`${CV} A`), 4)
    expect(one[0].scores.resume).toBeCloseTo(wrappers[1].scores.resume!, 9)
  })

  it("with RESUME_STRETCH_MIN_WORDS (off by default), doesn't lift a résumé of a few words", () => {
    process.env.RESUME_STRETCH_MIN_WORDS = '25'
    for (const text of ['Page 1 of 2', 'Jennifer Kowalczyk', 'Payroll Specialist']) {
      const wrappers = [wrap(0.45), wrap(0.2)]
      expect(stretchResumeScores(wrappers, text, 4)).toBe(1)
      expect(wrappers[0].scores.resume).toBe(0.45)
      expect(rememberedStretch(text)).toBe(1)
    }
    expect(stretchAllowed(CV)).toBe(true)
    delete process.env.RESUME_STRETCH_MIN_WORDS
    expect(stretchAllowed('Payroll Specialist')).toBe(true)
  })
})
