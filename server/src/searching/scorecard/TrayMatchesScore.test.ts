import { describe, expect, it } from 'vitest'
import { explainScorecard, loadScorecardConfig, scoreScorecard, type ScorecardAnswers } from './CompanyScorecard.js'

/**
 * 9.100.1 (the owner, 2026-10-22: Anthropic's medals tray showed a different Impact from its employer page): the tray's
 * breakdown must add up to the score for hand answers too, whose layers (layer_hand.json, layer_worker.json) hold rows typed
 * for one kind of employer. The scoring lock explains its employers through the model answers' layer, which has none, so it
 * never saw the tray pool other kinds' typed rows with the employer's own (ScoreLayer.rowApplies).
 */
describe('9.100.1: the tray adds up to the score for model, hand and worker answers of every type', () => {
  const config = loadScorecardConfig()
  const types = Object.keys(config.layer?.overall.typePoints ?? {})

  const answersFor = (type: string, by: 'model' | 'hand' | 'worker'): ScorecardAnswers => ({
    audit: {
      ...(by === 'worker' ? { answered_by: 'hand', scored_by: 'worker' } : by === 'hand' ? { answered_by: 'hand' } : {}),
      organisation_size: 'large_1000_plus', ownership_structure: 'nonprofit_or_charity',
      legal_severity: 'serious', legal_status: 'settled', legal_pattern: 'several', allegation_gravity: 'harm_to_people',
      legal_severity_source: 3, legal_status_source: 3, allegation_gravity_source: 3,
    },
    qualityOfLife: { review_rating: 3.8 },
    impact: { organisation_type: type, reach: 'gold', essential_needs: 'silver' },
  } as unknown as ScorecardAnswers)

  it('has types to check', () => {
    expect(types.length).toBeGreaterThan(20)
  })

  for (const by of ['model', 'hand', 'worker'] as const) {
    it(`explains every score exactly (${by} answers)`, () => {
      const problems: string[] = []
      for (const type of types) {
        const answers = answersFor(type, by)
        const scores = scoreScorecard(config, answers)
        const explained = explainScorecard(config, answers)
        for (const part of ['audit', 'qualityOfLife', 'impact'] as const) {
          const gap = explained[part].final - scores[part]
          if (Math.abs(gap) > 1e-6) problems.push(`${type} ${part}: tray ${explained[part].final.toFixed(3)} vs score ${scores[part].toFixed(3)}`)
        }
      }
      expect(problems).toEqual([])
    }, 120_000)
  }
})
