import { describe, expect, it } from 'vitest'
import { loadScorecardConfig, readsAnswers, scorecardConfigFor } from './CompanyScorecard.js'

// After v11's adoption (2026-10-07) the live scorecard can't read v10's answers: an employer not yet asked again keeps its
// v10 scores, and its breakdown is v10's frozen config's (prompts/company_ai_v10/).
describe('scorecard versions', () => {
  it("reads each stored scorecard with the config it was written under", () => {
    const live = loadScorecardConfig()
    expect(scorecardConfigFor(live.scorecardVersion)).toBe(live)
    if (live.scorecardVersion === 'v11') {
      const v10 = scorecardConfigFor('v10')!
      expect(v10.scorecardVersion).toBe('v10')
      expect(readsAnswers(live, 'v10')).toBe(false)
      expect(v10.questions.impact.some((question) => question.key === 'impact_area')).toBe(true)
    }
    expect(scorecardConfigFor('v3')).toBeNull()
    expect(scorecardConfigFor('../x')).toBeNull()
  })
})
