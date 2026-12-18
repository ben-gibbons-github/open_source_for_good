import { statedCount } from './MedalScorecard.js'
import { existsSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'
import { configFor, explainScorecard, gateAnswers, scorecardMatrix, scoreScorecard, type ScorecardConfig } from './CompanyScorecard.js'
import { medalImpact, medalShares, sidePoints } from './MedalScorecard.js'

// Scorecard v11's medals (python/scorecard_v11.py) against Python: the candidate's exported scorecard (made from the live v10
// export: `python3 -c "import scorecard_v11; scorecard_v11.write_candidate()"`) and the parity fixture of cases it writes.
const here = path.dirname(fileURLToPath(import.meta.url))
const CANDIDATE = path.resolve(here, '../../../prompts/company_ai_v11_candidate/scorecard.json')
// v10's export, frozen when v11 replaced it (before, the live one).
const LIVE = path.resolve(here, '../../../prompts/company_ai_v10/scorecard.json')
const FIXTURE = path.join(here, 'v11_parity.json')
// The golden answers under v11, with Python's scores (python/export_scorecard.py --v11-candidate).
const GOLDEN = path.join(here, 'v11_golden_parity.json')
const ready = existsSync(CANDIDATE) && existsSync(FIXTURE)

interface Case {
  name: string
  impact: Record<string, string>
  audit: Record<string, string>
  qualityOfLife: Record<string, string>
  expected: { impact: number; start: number; shares: Record<string, number>; levels: Record<string, string>; floor: number; final: number; side: { audit: number; qualityOfLife: number } }
  /** The same under example re-balance knots for Impact (a fitted stretch would be one). */
  knots: Array<[number, number]>
  withKnots: { impact: number; start: number; floor: number; final: number; shares: Record<string, number> }
}

describe.skipIf(!ready)('scorecard v11 medals', () => {
  const config = ready ? JSON.parse(readFileSync(CANDIDATE, 'utf8')) as ScorecardConfig : (null as unknown as ScorecardConfig)
  const cases = ready ? JSON.parse(readFileSync(FIXTURE, 'utf8')) as Case[] : []

  it('scores Impact and the side points as Python does', () => {
    for (const c of cases) {
      const answers = { impact: c.impact, audit: c.audit, qualityOfLife: c.qualityOfLife }
      // 9.13.0: a case's own size's medals (a large employer's deductions read for its size).
      const medals = configFor(config, answers).medals!
      expect(medalImpact(medals, answers), c.name).toBeCloseTo(c.expected.impact, 9)
      const { start, shares, floor, final } = medalShares(medals, answers)
      expect(start, c.name).toBeCloseTo(c.expected.start, 9)
      expect(floor, c.name).toBeCloseTo(c.expected.floor, 9)
      expect(final, c.name).toBeCloseTo(c.expected.final, 9)
      for (const share of shares) {
        expect(share.points, `${c.name}: ${share.key}`).toBeCloseTo(c.expected.shares[share.key], 9)
        expect(share.level.name, `${c.name}: ${share.key}`).toBe(c.expected.levels[share.key])
      }
      expect(sidePoints(medals, answers, 'audit'), c.name).toBeCloseTo(c.expected.side.audit, 9)
      expect(sidePoints(medals, answers, 'qualityOfLife'), c.name).toBeCloseTo(c.expected.side.qualityOfLife, 9)
    }
  })

  it('shows Impact as a sum: the start, each share (none negative) and the floor add up to the score', () => {
    for (const c of cases) {
      const answers = { impact: c.impact, audit: c.audit, qualityOfLife: c.qualityOfLife }
      const explained = explainScorecard(config, answers).impact
      const sum = explained.base + explained.answers.reduce((total, step) => total + step.points, 0) + explained.added.reduce((total, line) => total + line.points, 0)
      expect(sum, c.name).toBeCloseTo(explained.final, 9)
      expect(explained.final, c.name).toBeCloseTo(scoreScorecard(config, answers).impact, 9)
      expect(explained.answers.every((step) => step.points >= -1e-9), c.name).toBe(true)
    }
  })

  it('re-balances Impact as Python does: a lowering scales the breakdown, a lift is a line of its own', () => {
    for (const c of cases) {
      const answers = { impact: c.impact, audit: c.audit, qualityOfLife: c.qualityOfLife }
      const knotted = { ...config, rebalance: { ...(config.rebalance ?? {}), impact: c.knots } } as ScorecardConfig
      expect(scoreScorecard(knotted, answers).impact, c.name).toBeCloseTo(c.withKnots.impact, 9)
      const explained = explainScorecard(knotted, answers).impact
      expect(explained.base, c.name).toBeCloseTo(c.withKnots.start, 9)
      expect(explained.final, c.name).toBeCloseTo(c.withKnots.final, 9)
      for (const step of explained.answers) expect(step.points, `${c.name}: ${step.key}`).toBeCloseTo(c.withKnots.shares[step.key], 9)
      const sum = explained.base + explained.answers.reduce((total, step) => total + step.points, 0) + explained.added.reduce((total, line) => total + line.points, 0)
      expect(sum, c.name).toBeCloseTo(explained.final, 9)
    }
  })

  it("keeps v10's Org Health and Quality of Life for the same answers, plus the new categories' points", () => {
    const live = JSON.parse(readFileSync(LIVE, 'utf8')) as ScorecardConfig
    const reference = live.reference!.questions
    const base = {
      audit: Object.fromEntries(live.questions.audit.filter((q) => reference[q.key] !== undefined).map((q) => [q.key, reference[q.key]])),
      qualityOfLife: Object.fromEntries(live.questions.qualityOfLife.filter((q) => reference[q.key] !== undefined).map((q) => [q.key, reference[q.key]])),
      impact: {},
    }
    // Since 9.12.0 v11 re-balances these two scores with its own knots (scorecard_v11.SIDE_REBALANCE): v10's fitted points are
    // read through them.
    const throughV11 = { ...live, rebalance: { ...live.rebalance, audit: config.rebalance!.audit, qualityOfLife: config.rebalance!.qualityOfLife } } as ScorecardConfig
    // Since 9.15.0 v11 weighs some of v10's fitted points by a multiplier (scorecard_v11.FEATURE_SCALES): v10's features carry
    // v11's weights where v11 has them (Openness is Governance).
    throughV11.points = structuredClone(live.points)
    for (const score of ['audit', 'qualityOfLife'] as const) {
      const v11Weight = new Map(config.points[score].features.map((feature, i) => [feature, config.points[score].weights[i]]))
      const part = throughV11.points[score]
      part.weights = part.features.map((feature, i) => v11Weight.get(({ transparency: 'governance', 'transparency?': 'governance?' } as Record<string, string>)[feature] ?? feature) ?? part.weights[i])
    }
    // Openness and Governance on the levels they share (high is Reports, moderate Named); This Posting and Pay Model ordinary.
    for (const [openness, governance] of [['high', 'reports'], ['moderate', 'named'], ['opaque', 'opaque']]) {
      const v10 = scoreScorecard(throughV11, { ...base, audit: { ...base.audit, transparency: openness } })
      const v11 = scoreScorecard(config, { ...base, audit: { ...base.audit, governance }, qualityOfLife: { ...base.qualityOfLife, worker_ownership: 'gold' } })
      expect(v11.audit, openness).toBeCloseTo(v10.audit, 9)
      expect(v11.qualityOfLife, openness).toBeCloseTo(Math.min(100, v10.qualityOfLife + config.medals!.questions.find((q) => q.key === 'worker_ownership')!.levels.find((l) => l.name === 'gold')!.points), 9)
    }
    // A scam answer no longer moves Org Health (it hides the employer instead).
    const scam = scoreScorecard(config, { ...base, audit: { ...base.audit, governance: 'reports', posting_legitimacy: 'likely_scam', hiring_model: 'mlm_or_pay_to_work' } })
    const plain = scoreScorecard(config, { ...base, audit: { ...base.audit, governance: 'reports' } })
    expect(scam.audit).toBeCloseTo(plain.audit, 9)
  })

  it('offers every medal in the tray with what it takes, best first, and marks the counted one', () => {
    const answers = { impact: { reach: 'titanium', philanthropy: 'platinum', essential_needs: 'silver', essential_needs_source: 3, essential_needs_fact: '12,400 patients a year' }, audit: {}, qualityOfLife: {} }
    const matrix = scorecardMatrix(config, answers).impact
    const reach = matrix.rows.find((row) => row.key === 'reach')!
    expect(reach.options.map((option) => option.name)).toEqual(['Titanium', 'Platinum', 'Gold', 'Silver', 'Bronze', 'Baseline'])
    // 9.73.0: Reach counts at its own level, no longer held to the best people-serving medal.
    expect(reach.options.find((option) => option.chosen)!.name).toBe('Titanium')
    expect(matrix.rules.find((rule) => rule.kind === 'cap' && rule.label.startsWith('Reach'))).toBeUndefined()
    const essential = matrix.rows.find((row) => row.key === 'essential_needs')!.options.find((option) => option.chosen)!
    expect(essential.fact).toBe('12,400 patients a year')
    expect(matrix.rows.find((row) => row.key === 'essential_needs')!.options.every((option) => option.medal === 0 || option.threshold)).toBe(true)
    // The environment's fossil-fuel level hides the employer: the tray doesn't offer it.
    expect(matrix.rows.find((row) => row.key === 'environment')!.options.some((option) => option.value === 'severe')).toBe(false)
    expect(matrix.rows.some((row) => row.key === 'harmful_business')).toBe(false)
  })

  it('says a category added after the answer was written was not asked yet, and an answer that found nothing was', () => {
    const noteOf = (impact: Record<string, unknown>) => scorecardMatrix(config, { impact, audit: {}, qualityOfLife: {} }).impact.rows
      .find((row) => row.key === 'future_impact')!.note ?? ''
    expect(noteOf({ essential_needs: 'silver', reach: 'bronze' })).toMatch(/^Not asked yet/)
    expect(noteOf({ essential_needs: 'silver', future_impact: 'none_found' })).toBe('')
    expect(noteOf({ essential_needs: 'silver', future_impact: 'gold' })).toBe('')
  })

  it("names a finding only by what the research didn't find (the tray's no-accusations rule)", () => {
    for (const harm of ['serious', 'systemic']) {
      const answers = { impact: { harm_to_people_served: harm, harm_to_people_served_source: 2, environment: 'major', environment_source: 3 }, audit: {}, qualityOfLife: {} }
      for (const key of ['harm_to_people_served', 'environment']) {
        const row = scorecardMatrix(config, answers).impact.rows.find((r) => r.key === key)!
        const definitions = Object.entries(config.citationCues![key].levels)
          .filter(([name]) => config.medals!.questions.find((q) => q.key === key)!.levels.find((l) => l.name === name)!.points < 0).map(([, text]) => text)
        for (const option of row.options) {
          for (const text of definitions) {
            expect(option.detail, `${key} ${option.value}`).not.toContain(text)
            expect(option.threshold ?? '', `${key} ${option.value}`).not.toContain(text)
          }
        }
        const step = explainScorecard(config, answers).impact.answers.find((s) => s.key === key)!
        for (const text of definitions) expect(step.answer).not.toContain(text)
      }
    }
  })

  it.skipIf(!existsSync(GOLDEN))('scores the golden answers under v11 exactly as Python does', () => {
    const golden = JSON.parse(readFileSync(GOLDEN, 'utf8')) as { cases: Array<{ employer: string; evidenceCount: number; rubric: Record<string, unknown>; expected: Record<string, any> }> }
    expect(golden.cases.length).toBeGreaterThan(20)
    for (const testCase of golden.cases) {
      const { answers, dropped } = gateAnswers(config, testCase.rubric, testCase.evidenceCount)
      const scores = scoreScorecard(config, answers)
      const label = testCase.employer
      expect(dropped, label).toBe(testCase.expected.dropped)
      expect(scores.audit, label).toBeCloseTo(testCase.expected.audit, 6)
      expect(scores.impact, label).toBeCloseTo(testCase.expected.impact, 6)
      expect(scores.qualityOfLife, label).toBeCloseTo(testCase.expected.qualityOfLife, 6)
      expect(scores.auditLimited, label).toBe(testCase.expected.auditLimited)
      expect(scores.qualityOfLifeLimited, label).toBe(testCase.expected.qualityOfLifeLimited)
      expect(scores.penalties, label).toEqual(testCase.expected.penalties)
    }
  })
})

describe('9.52.0: a Reach set by a cited count of people', () => {
  it('reads the counts a fact states', () => {
    expect(statedCount('care delivered to over two million children in poverty globally')).toBe(2_000_000)
    expect(statedCount('serves 2.3 million children')).toBe(2_300_000)
    expect(statedCount('150,000 patients a year')).toBe(150_000)
    expect(statedCount('no number here')).toBeNull()
    // 2026-10-14: grouped digits are one number, whatever the separator
    expect(statedCount('203 379 residents')).toBe(203_379)
    expect(statedCount('203\u00a0379 residents')).toBe(203_379)
    expect(statedCount('12\u202f500 patients')).toBe(12_500)
    expect(statedCount('203.379 Einwohner')).toBe(203_379)
    expect(statedCount('2.000.000 Menschen')).toBe(2_000_000)
    expect(statedCount("12'500 Kinder")).toBe(12_500)
    expect(statedCount('1.500 million')).toBe(1_500_000)
    expect(statedCount('1,5 Mio')).toBe(1_500_000)
    expect(statedCount('1,234.5 visits')).toBe(1234.5)
    expect(statedCount('in 2024 500 staff')).toBe(2024)
  })
  it('counts Reach at the level its answer gives, by count or by place, with or without a people-serving medal (9.73.0)', async () => {
    const { countedLevels } = await import('./MedalScorecard.js')
    const { loadScorecardConfig } = await import('./CompanyScorecard.js')
    const medals = loadScorecardConfig().medals!
    const base = { reach: 'titanium', reach_source: 75, reach_fact: 'care delivered to over two million children in poverty globally' }
    const withMedal = { audit: {}, qualityOfLife: {}, impact: { ...base, serving_vulnerable: 'platinum', serving_vulnerable_source: 75 } } as any
    expect(countedLevels(medals, withMedal).get('reach')!.name).toBe('titanium')
    const placeOnly = { audit: {}, qualityOfLife: {}, impact: { ...withMedal.impact, reach_fact: 'delivered in several countries' } } as any
    expect(countedLevels(medals, placeOnly).get('reach')!.name).toBe('titanium')
    const noMedal = { audit: {}, qualityOfLife: {}, impact: { ...base } } as any
    expect(countedLevels(medals, noMedal).get('reach')!.name).toBe('titanium')
    const harmful = { audit: {}, qualityOfLife: {}, impact: { ...base, harmful_business: 'core' } } as any
    expect(countedLevels(medals, harmful).get('reach')!.name).not.toBe('titanium')
  })
})
