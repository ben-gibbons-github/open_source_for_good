import { describe, expect, it } from 'vitest'
import { MEDALS, referenceAnswers, SCORE_NAMES, scorecardConfigFor, scorecardMatrix } from './CompanyScorecard.js'

// 8.33.0, the owner's asks: Titanium above Platinum ("there's a platinum medal above a platinum medal. Transform the rank
// above to Titanium"), and every new rank shown in the tray.

// Scorecard v10's tray (its ranks, Area of Impact's badges), on its frozen config since v11's adoption; v11's medals are
// MedalScorecard.test.ts's.
describe('Scorecard medals', () => {
  const config = scorecardConfigFor('v10')!
  const matrix = scorecardMatrix(config, referenceAnswers(config)!)
  const rows = SCORE_NAMES.flatMap((score) => matrix[score].rows)
  const medalsOf = (key: string) => Object.fromEntries((rows.find((row) => row.key === key)?.options ?? []).map((option) => [option.value, option.medal]))

  it('climbs one medal a level, Titanium above Platinum, never two of a kind', () => {
    // 9.90.0: Diamond, the figure-set medals' verified top (python/medal_steps.py).
    expect(MEDALS).toEqual(['Baseline', 'Bronze', 'Silver', 'Gold', 'Platinum', 'Titanium', 'Diamond'])
    // A category's levels can earn the same (Area of Impact's nine mission areas share one medal); the rest climb. A
    // figure-set medal's two half-steps share their metal and differ by name ("Silver 1", "Silver 2", 9.90.0).
    for (const row of rows.filter((row) => row.key !== 'impact_area')) {
      const medals = row.options.filter((option) => option.medal !== undefined && option.medal > 0).map((option) => option.name)
      expect(new Set(medals).size, row.key).toBe(medals.length)
    }
    expect(medalsOf('treatment')).toMatchObject({ very_respectful: 5, respectful: 4 })
  })

  it('shows every new rank in the tray with its medal', () => {
    expect(medalsOf('product_service_health')).toMatchObject({ world_class_reputation: 5, exceptional_reputation: 4 })
    expect(medalsOf('public_controversies')).toMatchObject({ praised_for_the_vulnerable: 5, very_positive: 4 })
    expect(medalsOf('financial_health')).toMatchObject({ exceptional_strength: 5 })
    expect(medalsOf('harm_to_people_served')).toMatchObject({ exceptional_care: 5, precautionary: 4 })
    expect(medalsOf('transparency')).toMatchObject({ self_auditing: 4 })
    expect(medalsOf('physical_safety')).toMatchObject({ strong_safety: 3, exceptional_safety: 4 })
    expect(medalsOf('harm')).toMatchObject({ positive_footprint: 4, exceptional_footprint: 5 })
    expect(medalsOf('depth_of_need')).toMatchObject({ desperate: 5 })
  })

  it("says only \"Baseline\" for Area of Impact's ordinary business (the owner, 2026-10-06)", () => {
    const baseline = rows.find((row) => row.key === 'impact_area')?.options.find((option) => option.value === 'ordinary_commercial')
    expect(baseline).toMatchObject({ name: 'Baseline', detail: '', medal: 0 })
    expect(baseline?.threshold).toBeUndefined()
  })
})
