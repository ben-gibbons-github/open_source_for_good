import { afterEach, describe, expect, it } from 'vitest'
import { explainScorecard, loadScorecardConfig, scoreScorecard, type ScorecardAnswers } from './CompanyScorecard.js'
import { balanceFor, balancedImpact, categoryBalance, CLIMATE_CATEGORY, purposeCategory, resetCategoryBalanceForTesting } from './CategoryBalanceLayer.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { getEmployerBadgeEligibility, IMPACT_BADGE_MIN_AVERAGE_SCORE, IMPACT_BADGE_MIN_IMPACT_SCORE } from '../../utils/EmployerBadgeEligibility.js'
import { balanced } from '../../server/iomodule/ioOnEmployerScorecard.js'

/**
 * 9.107.0, the category balance as a layer on top of the scores visitors see (the owner, 2026-10-23: "make it a layer applied on
 * top of scores just like how we re-balance scores when they go to the server. Calculate score alignment for our goal on the
 * pre-balance scores"): the scorer and the stored scores never read it; the served Impact (tiles, rankings, the badge bar) adds
 * the employer's points; off with CATEGORY_BALANCE=false. Climate is never lowered; impact businesses join by purpose.
 * The medians are checked on every stored employer by `python3 python/category_balance.py check`, the fitted file by
 * python/tests/test_category_balance.py; the tray's last step by the scorecard socket (ioOnEmployerScorecard.ts).
 */
const config = loadScorecardConfig()
const balance = categoryBalance()!
const typeCategories = (config as unknown as { typeCategories?: Record<string, string[]> }).typeCategories ?? {}

function answers(type: string, extra: Record<string, unknown> = {}): ScorecardAnswers {
  return {
    audit: { organisation_size: 'medium_100_to_999', ownership_structure: 'nonprofit_or_charity' },
    qualityOfLife: { review_rating: 3.9, recommend_pct: 72 },
    impact: { organisation_type: type, ...extra },
  } as unknown as ScorecardAnswers
}

const employer = (name: string, impact: number) => ({
  name, ai_summary: 'Summary', ai_score: 70, ai_red_flag_score: 0, ai_impact_summary: 'Impact', ai_impact_score: impact,
  employeeQualityOfLifeSummary: 'QoL', employeeQualityOfLifeScore: 72, promptVersion: '8.0',
})

describe('9.107.0: the category balance, a layer on top of the shown scores', () => {
  afterEach(() => {
    delete process.env.CATEGORY_BALANCE
    resetCategoryBalanceForTesting()
  })

  it('is fitted for the impact types only, and never lowers Climate', () => {
    expect(balance.target).toBeGreaterThan(60)
    expect(new Set(Object.keys(balance.types))).toEqual(new Set(Object.keys(typeCategories)))
    for (const [type, { points }] of Object.entries(balance.types)) {
      if (typeCategories[type].includes(CLIMATE_CATEGORY)) expect(points, type).toBeGreaterThanOrEqual(0)
    }
    expect(balance.purposeCategories?.[CLIMATE_CATEGORY]?.points ?? 0).toBeGreaterThanOrEqual(0)
    for (const type of ['software_or_internet', 'manufacturing_or_industrial', 'retail_or_grocery', 'staffing_or_recruiting']) {
      expect(balanceFor({ organisation_type: type }).points, type).toBe(0)
    }
  })

  it('leaves the scorer and the stored scores without it', () => {
    expect((config.layer as unknown as Record<string, unknown>).balance).toBeUndefined()
    for (const type of Object.keys(balance.types).slice(0, 6)) {
      const a = answers(type, { reach: 'gold' })
      const on = scoreScorecard(config, a)
      process.env.CATEGORY_BALANCE = 'false'
      const off = scoreScorecard(config, a)
      delete process.env.CATEGORY_BALANCE
      expect(on.impact, type).toBe(off.impact)
      expect(on.overall, type).toBe(off.overall)
    }
  })

  it('adds the employer\'s points to the served Impact (tiles, rankings, badge bar), not to the raw one, and is off when switched off', () => {
    resetCategoryBalanceForTesting(balance, new Map([['some school district', 5.8], ['some aid group', -13.5]]))
    expect(getEffectiveUnifiedCompanyAiScores(employer('Some School District', 70) as never).impactScore).toBeCloseTo(75.8, 9)
    expect(getEffectiveUnifiedCompanyAiScores(employer('Some School District', 70) as never, { raw: true }).impactScore).toBe(70)
    expect(getEffectiveUnifiedCompanyAiScores(employer('Some Aid Group', 95) as never).impactScore).toBeCloseTo(81.5, 9)
    expect(getEffectiveUnifiedCompanyAiScores(employer('Somebody Else', 70) as never).impactScore).toBe(70)
    expect(balancedImpact('Some School District', 98)).toBe(100)
    expect(balancedImpact('Some School District', 0)).toBe(0)
    // The badge bar (9.126.0: Impact 70.76, average 85.76) reads the balanced Impact: 65 + 5.8 = 70.8 clears it, with high averages.
    expect(getEmployerBadgeEligibility({ ...employer('Some School District', 65), ai_score: 100, employeeQualityOfLifeScore: 100 } as never).eligible).toBe(true)
    process.env.CATEGORY_BALANCE = 'false'
    expect(getEffectiveUnifiedCompanyAiScores(employer('Some School District', 70) as never).impactScore).toBe(70)
    expect(getEmployerBadgeEligibility({ ...employer('Some School District', 65), ai_score: 100, employeeQualityOfLifeScore: 100 } as never).eligible).toBe(false)
  })

  it('lets an impact business join a category by its checked purpose, with that category\'s points', () => {
    const rules = balance.purposeRules!
    const cases: Array<[Record<string, unknown>, string | null]> = [
      [{ organisation_type: 'software_or_internet', product_purpose: 'serves_public_good' }, 'Tech, AI & Media for good'],
      [{ organisation_type: 'software_or_internet', product_purpose: 'business_product' }, null],
      [{ organisation_type: 'media_or_entertainment', purpose_media_or_entertainment: 'news_or_public_interest' }, 'Tech, AI & Media for good'],
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'clean_or_health_products' }, CLIMATE_CATEGORY],
      // 9.108.0: a clean-or-health manufacturer whose main products serve health or the life sciences joins Health instead.
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'clean_or_health_products', clean_or_health_kind: 'health_or_life_science' }, 'Health, MedTech & Mental Care'],
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'clean_or_health_products', clean_or_health_kind: 'clean_energy_or_efficiency' }, CLIMATE_CATEGORY],
      // 9.108.1 (the coordinator): a checked clean-energy maker joins Climate whatever its purpose answer; a safety-only maker joins none.
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'general_industrial', clean_or_health_kind: 'clean_energy_or_efficiency' }, CLIMATE_CATEGORY],
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'clean_or_health_products', clean_or_health_kind: 'safety' }, null],
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'general_industrial', clean_or_health_kind: 'safety' }, null],
      [{ organisation_type: 'manufacturing_or_industrial', manufacturing_product_line: 'efficiency_or_electrification' }, CLIMATE_CATEGORY],
      [{ organisation_type: 'manufacturing_or_industrial', purpose_manufacturing_or_industrial: 'general_industrial' }, null],
      [{ organisation_type: 'utility', purpose_utility: 'water_or_public_power' }, null],
      [{ organisation_type: 'utility', purpose_utility: 'water_or_public_power', climate_solutions: 'bronze' }, CLIMATE_CATEGORY],
      [{ organisation_type: 'construction_or_real_estate', purpose_construction_or_real_estate: 'green_affordable_or_public' }, 'Social Safety, Housing & Community'],
      [{ organisation_type: 'construction_or_real_estate', purpose_construction_or_real_estate: 'green_affordable_or_public', climate_solutions: 'silver' }, CLIMATE_CATEGORY],
      [{ organisation_type: 'health_insurer_or_benefits', purpose_health_insurer_or_benefits: 'public_programme_or_nonprofit_plan' }, 'Health, MedTech & Mental Care'],
      [{ organisation_type: 'retail_or_grocery', purpose_retail_or_grocery: 'essentials_or_health' }, null],
    ]
    for (const [impact, category] of cases) {
      expect(purposeCategory(rules, impact), JSON.stringify(impact)).toBe(category)
      const { points } = balanceFor(impact)
      expect(points).toBe(category ? balance.purposeCategories?.[category]?.points ?? 0 : 0)
    }
  })

  it('ends the tray\'s Impact with a "Balanced across impact categories" step, so it adds up to the shown Impact', () => {
    for (const [type, { points }] of Object.entries(balance.types)) {
      const a = answers(type, { reach: 'silver' })
      const ex = explainScorecard(config, a)
      const out = balanced(ex, a.impact as Record<string, unknown>, 'employers of this kind').impact
      const shown = Math.max(0, Math.min(100, ex.impact.final + points))
      expect(out.final, type).toBeCloseTo(Math.abs(points) < 0.005 ? ex.impact.final : shown, 9)
      if (Math.abs(points) >= 0.005) {
        const last = out.added[out.added.length - 1]
        expect(last.label.startsWith('Balanced across impact categories'), type).toBe(true)
        expect(ex.impact.final + last.points, type).toBeCloseTo(out.final, 9)
      }
      expect(balanced(ex, a.impact as Record<string, unknown>, 'x').audit).toBe(ex.audit)
    }
    process.env.CATEGORY_BALANCE = 'false'
    const a = answers('school_or_district')
    const ex = explainScorecard(config, a)
    expect(balanced(ex, a.impact as Record<string, unknown>, 'x').impact.final).toBe(ex.impact.final)
  })
})

describe('9.126.0: the impact badge bar (the owner, 2026-10-26: "Adopt it")', () => {
  it('is Impact 70.76 and average 85.76 on the user-facing scores', () => {
    expect(IMPACT_BADGE_MIN_IMPACT_SCORE).toBe(70.76)
    expect(IMPACT_BADGE_MIN_AVERAGE_SCORE).toBe(85.76)
  })
  it('an employer with Impact 60 is not eligible whatever its averages (the bar is Impact 70.76)', () => {
    process.env.CATEGORY_BALANCE = 'false'
    try {
      const plain = { ...employer('Plain Co', 60), ai_score: 100, employeeQualityOfLifeScore: 100 } as never
      expect(getEmployerBadgeEligibility(plain).eligible).toBe(false)
    } finally {
      delete process.env.CATEGORY_BALANCE
    }
  })
})
