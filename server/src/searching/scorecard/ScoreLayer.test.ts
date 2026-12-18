import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterEach, describe, expect, it } from 'vitest'
import { configFor, explainScorecard, loadScorecardConfig, scoreScorecard, scorecardMatrix, scoreWeightFactors, type ScorecardAnswers, type ScoreName } from './CompanyScorecard.js'
import { setHandAnswersForTesting, withHandAnswers } from './HandAnswers.js'
import { scoreFloorReasons } from './RedFlagHiding.js'
import { destackGroups, handClean, routineRecord, isWorkerBatchId, layeredScores, layerValue, postedPayShare, ventureRound, type ScoreLayer } from './ScoreLayer.js'

const here = path.dirname(fileURLToPath(import.meta.url))
const fixture = JSON.parse(readFileSync(path.join(here, 'layer_parity.json'), 'utf8')) as {
  layer: ScoreLayer
  cases: Array<{ key: string; answers: ScorecardAnswers; base: Record<ScoreName, number>; expected: Record<ScoreName | 'overall', number> }>
}

describe('9.18.0: the scores fitted to the readers\' grades', () => {
  it('scores the fixture exactly as the Python mirror does (experiments/2026-10-10_vibe_server_port.ipynb, layer_parity.json)', () => {
    loadScorecardConfig()   // 9.101.0: the questions asked of each type (type_questions.json), which the mirror reads too
    expect(fixture.cases.length).toBeGreaterThan(50)
    for (const testCase of fixture.cases) {
      const got = layeredScores(fixture.layer, testCase.answers, testCase.base)
      for (const key of ['audit', 'qualityOfLife', 'impact', 'overall'] as const) {
        expect(Math.abs(got[key] - testCase.expected[key]), `${testCase.key} ${key}`).toBeLessThan(1e-9)
      }
    }
  })

  it('reads a rare level as the level it counts as, an absent answer as its default, a band from its number', () => {
    expect(layerValue({ question: 'q', levels: [], points: 0, part: 'audit', field: 'financial_health', missing: 'missing', map: { exceptional_strength: 'strong' } },
      { audit: { financial_health: 'exceptional_strength' } })).toBe('strong')
    expect(layerValue({ question: 'q', levels: [], points: 0, part: 'impact', field: 'environment', missing: 'missing', map: { missing: 'none_found' } }, { impact: {} })).toBe('none_found')
    expect(layerValue({ question: 'q', levels: [], points: 0, part: 'audit', field: 'allegation_gravity', missing: 'missing' }, { audit: { allegation_gravity: null } })).toBe('missing')
    const band = { question: 'review rating', levels: [], points: 0, derived: 'band' as const, part: 'qualityOfLife' as const, field: 'review_rating',
      edges: [0, 3, 3.5, 4, 4.5, 5.01], labels: ['under 3', '3-3.5', '3.5-4', '4-4.5', '4.5+'], right: false, staffingOnly: false }
    expect(layerValue(band, { qualityOfLife: { review_rating: 3.5 } })).toBe('3.5-4')
    expect(layerValue(band, { qualityOfLife: {} })).toBe('unknown')
    expect(layerValue({ ...band, staffingOnly: true }, { qualityOfLife: { review_rating: 4 } })).toBe('n/a')
  })

  it('reads the posted-pay share and a venture round from a prompt', () => {
    expect(postedPayShare('...\nPay on its job ads: posted on 14 of the 15 job ads tracked here\n')).toBeCloseTo(14 / 15, 12)
    expect(postedPayShare('no line')).toBeNull()
    const prompt = '## Research evidence\n### What the employer is\n[1] example.com: raised a Series B led by...\n### Lawsuits\n[2] x.com: venture-backed rival sued'
    expect(ventureRound(prompt)).toBe('yes')
    expect(ventureRound('## Research evidence\n### Lawsuits\n[2] x.com: a venture-backed rival')).toBe('no')
  })

  it('gives the live scores an overall: their weighted mean with the type\'s and care cell\'s points', () => {
    const config = loadScorecardConfig()
    if (!config.layer) return
    const scores = scoreScorecard(config, fixture.cases[0].answers)
    expect(typeof scores.overall).toBe('number')
    expect(scores.base).toBeDefined()
    const factors = scoreWeightFactors()
    // the owner, 2026-12-12: the sliders' built-in factors are flat (impact x1, quality of life x1, org health x1), from the shared multipliers
    expect(factors).toEqual({ audit: 1, qualityOfLife: 1, impact: 1 })
  })

  it('floors scores on the readers\' scale by their overall, not the three scores\' mean', () => {
    expect(scoreFloorReasons({ audit: 45, qualityOfLife: 45, impact: 45, overall: 45 }, 50, 25, 40)).toEqual([])
    expect(scoreFloorReasons({ audit: 45, qualityOfLife: 45, impact: 45, overall: 38 }, 50, 25, 40)).toEqual(['overall under 40: 38'])
    expect(scoreFloorReasons({ audit: 45, qualityOfLife: 45, impact: 45 }, 50, 25, 40)).toEqual(["scores' mean under 50: 45"])
  })
})

describe('9.18.0: hand answers', () => {
  afterEach(() => setHandAnswersForTesting(null))
  const config = loadScorecardConfig()

  it('merge into the stored answer they were read for, with their own sources, and not into another', () => {
    setHandAnswersForTesting({
      acme: { savedAtMs: 100, answers: { impact: { organisation_type: 'hospital_or_health_system', organisation_type_source: 3 }, audit: { venture_round: 'no' } },
        sources: [{ n: 9, domain: 'example.org', date: '', title: 'Example', url: 'https://example.org/' }] },
    })
    const stored = { answers: { audit: { identity: 'verified' }, impact: { reach: 'bronze' } }, sources: [{ n: 1, domain: 'a.com', date: '', title: 'A', url: 'https://a.com/' }], savedAtMs: 100 }
    const merged = withHandAnswers(config, 'acme', stored)
    expect(merged.applied).toBe(true)
    expect(merged.answers.impact).toEqual({ reach: 'bronze', organisation_type: 'hospital_or_health_system', organisation_type_source: 3 })
    expect(merged.answers.audit).toEqual({ identity: 'verified', venture_round: 'no' })
    expect(merged.sources.map((source) => source.n)).toEqual([1, 9])
    // Asked again (a new answer, new evidence): its hand answers don't apply.
    expect(withHandAnswers(config, 'acme', { ...stored, savedAtMs: 200 }).applied).toBe(false)
    expect(withHandAnswers(config, 'other', stored).applied).toBe(false)
    // Merging twice changes nothing (the sources aren't appended again).
    expect(withHandAnswers(config, 'acme', { ...merged, savedAtMs: 100 }).sources.length).toBe(2)
  })
})

describe('9.110.0: a record whose findings are all routine (ScoreLayer.routineRecord)', () => {
  const routine = { legal_severity: ['minor', 'moderate'], worker_protection: ['minor'], harm_to_people_served: ['isolated'] }
  const at = (legal: string, worker = 'none_found', harm = 'none_found') =>
    ({ audit: { legal_severity: legal, worker_protection: worker }, impact: { organisation_type: 'hospital_or_health_system', harm_to_people_served: harm } })

  it('is a record that is not clean and whose every finding is at a routine level', () => {
    expect(routineRecord(at('none_found'), routine)).toBe(false)        // clean: the clean record's rung, not this one
    expect(routineRecord(at('minor'), routine)).toBe(true)
    expect(routineRecord(at('moderate', 'minor', 'isolated'), routine)).toBe(true)
    expect(routineRecord(at('none_found', 'minor'), routine)).toBe(true)
    expect(routineRecord(at('serious'), routine)).toBe(false)
    expect(routineRecord(at('minor', 'notable'), routine)).toBe(false)
    expect(routineRecord(at('minor', 'none_found', 'serious'), routine)).toBe(false)
    expect(routineRecord({ audit: { legal_severity: 'minor' } }, routine)).toBe(true)   // unanswered counts as nothing found
  })

  it('counts only inside its type, and every typed row earns less than the clean record less the guard\'s margin', () => {
    const row = { question: 'routine record (hospital_or_health_system)', levels: ['yes'], points: 2.5, derived: 'routineRecord' as const,
      onlyType: 'hospital_or_health_system', routine }
    expect(layerValue(row, at('minor'))).toBe('yes')
    expect(layerValue(row, { ...at('minor'), impact: { organisation_type: 'school_or_district' } })).toBe('n/a')
    const config = loadScorecardConfig()
    const rows = config.layer!.scores.audit.rows
    // 9.113.0: a type's clean record is the plain clean-record rows plus that type's own typed ones (a give-back in government).
    const clean = (type: string | undefined) => rows.filter((r) => r.derived === 'handClean' && (!r.onlyType || r.onlyType === type))
      .reduce((sum, r) => sum + r.points, 0)
    const typed = rows.filter((r) => r.derived === 'routineRecord')
    expect(typed.length).toBeGreaterThan(0)
    for (const r of typed) {
      expect(r.onlyType).toBeTruthy()
      expect(r.points).toBeGreaterThan(0)
      expect(r.points).toBeLessThanOrEqual(clean(r.onlyType) - 0.3)
    }
    // A typed clean-record row (9.113.0) keeps its type's clean record a positive start step, at least the margin above nothing.
    for (const r of rows.filter((x) => x.derived === 'handClean' && x.onlyType)) {
      expect(clean(r.onlyType)).toBeGreaterThanOrEqual(0.3)
    }
  })
})

describe('9.20.0: a clean record (any writer\'s since 9.101.0)', () => {
  const clean = { audit: { answered_by: 'hand', legal_severity: 'none_found', worker_protection: 'exemplary_practices' }, impact: { harm_to_people_served: 'none_found' } }
  const row = { question: 'hand_clean', levels: ['yes'], points: 5.65, derived: 'handClean' as const }

  it('is an answer with no legal matter, worker-protection finding or harm to the people it serves (not answered counts as nothing found), whoever wrote it', () => {
    expect(handClean(clean)).toBe(true)
    expect(handClean({ audit: { answered_by: 'hand' } })).toBe(true)
    // 9.101.0: the writer is provenance only.
    expect(handClean({ ...clean, audit: { ...clean.audit, answered_by: undefined } })).toBe(true)
    expect(handClean({ ...clean, audit: { ...clean.audit, legal_severity: 'minor' } })).toBe(false)
    expect(handClean({ ...clean, audit: { ...clean.audit, worker_protection: 'notable' } })).toBe(false)
    expect(handClean({ ...clean, impact: { harm_to_people_served: 'isolated' } })).toBe(false)
    expect(layerValue(row, clean)).toBe('yes')
    expect(layerValue(row, { audit: { legal_severity: 'none_found' } })).toBe('yes')
    expect(layerValue(row, { audit: { legal_severity: 'minor' } })).toBe('n/a')
  })

  it('lifts Org Health and Impact by the layer\'s rows, the same for a model answer and a hand answer', () => {
    const config = loadScorecardConfig()
    // 9.117.0: the pooled rows (typed give-backs count only inside their type: government, construction).
    const points = (score: ScoreName) => config.layer!.scores[score].rows.filter((r) => r.derived === 'handClean' && !r.onlyType).reduce((sum, r) => sum + r.points, 0)
    expect(points('audit')).toBeGreaterThan(0)
    const clean = { audit: { legal_severity: 'none_found', worker_protection: 'none_found', organisation_size: 'small_10_to_99' }, impact: { harm_to_people_served: 'none_found' }, qualityOfLife: {} }
    const record = { ...clean, audit: { ...clean.audit, legal_severity: 'minor', legal_severity_source: 2 } }
    const hand = (answers: ScorecardAnswers) => ({ ...answers, audit: { ...answers.audit, answered_by: 'hand' } })
    for (const answers of [clean, record]) expect(scoreScorecard(config, hand(answers))).toEqual(scoreScorecard(config, answers))
    expect(handClean(clean)).toBe(true)
    expect(handClean(record)).toBe(false)
  })
})

describe('9.101.0: one scoring per category, never by writer', () => {
  it('scores every answer with the one layer, whoever wrote it', () => {
    const config = loadScorecardConfig()
    expect(config.layer).toBeDefined()
    expect((config as unknown as Record<string, unknown>).layerHand).toBeUndefined()
    expect((config as unknown as Record<string, unknown>).layerWorker).toBeUndefined()
    const model = { audit: { legal_severity: 'serious', worker_protection: 'notable', organisation_size: 'large_1000_plus' }, impact: { harm_to_people_served: 'isolated' }, qualityOfLife: { review_rating: 3.6 } }
    const hand = { ...model, audit: { ...model.audit, answered_by: 'hand' } }
    const worker = { ...model, audit: { ...model.audit, answered_by: 'hand', scored_by: 'worker' } }
    for (const answers of [model, hand, worker]) expect(configFor(config, answers).layer).toBe(config.layer)
    expect(scoreScorecard(config, hand)).toEqual(scoreScorecard(config, model))
    expect(scoreScorecard(config, worker)).toEqual(scoreScorecard(config, model))
    // The batch id still marks a worker's answer, as provenance.
    expect(isWorkerBatchId('hand-2026-10-12-hk-3')).toBe(true)
    expect(isWorkerBatchId('hand-2026-10-12-sn-2')).toBe(true)
    expect(isWorkerBatchId('hand-2026-10-12-52644d')).toBe(false)
  })

  it('reads a question asked of one kind of employer for that kind alone, whatever another kind\'s answer holds', () => {
    const config = loadScorecardConfig()
    const layer = JSON.parse(JSON.stringify(config.layer))
    layer.scores.impact.rows.push({ question: 'purpose_hospital_or_health_system', part: 'impact', field: 'purpose_hospital_or_health_system', missing: 'none',
      levels: ['safety_net_or_academic'], points: 3 })
    const withRow = { ...config, layer }
    const answers = (type: string) => ({ audit: {}, impact: { organisation_type: type, purpose_hospital_or_health_system: 'safety_net_or_academic' }, qualityOfLife: {} }) as ScorecardAnswers
    const lift = (type: string) => scoreScorecard(withRow, answers(type)).impact - scoreScorecard(config, answers(type)).impact
    expect(lift('hospital_or_health_system')).toBeCloseTo(3, 1)
    expect(lift('human_services_nonprofit')).toBeCloseTo(0, 9)
  })
})

describe('9.50.0: refits inside an organisation type', () => {
  it('counts a typed row only for its type, the same in the scorer and the tray', () => {
    const config = loadScorecardConfig()
    const layer = JSON.parse(JSON.stringify(config.layer))
    layer.scores.impact.rows.push({ question: 'depth_of_need (university_or_college refit)', derived: 'typed', onlyType: 'university_or_college',
      part: 'impact', field: 'depth_of_need', missing: 'commercial_or_other', levels: ['serious_need'], points: 2.5 })
    const withRow = { ...config, layer }
    const answers = (type: string) => ({ audit: {}, impact: { organisation_type: type, depth_of_need: 'serious_need' },
      qualityOfLife: {} }) as ScorecardAnswers
    const university = scoreScorecard(withRow, answers('university_or_college')).impact - scoreScorecard(config, answers('university_or_college')).impact
    const school = scoreScorecard(withRow, answers('school_or_district')).impact - scoreScorecard(config, answers('school_or_district')).impact
    expect(university).toBeCloseTo(2.5, 1)
    expect(school).toBeCloseTo(0, 9)
    for (const type of ['university_or_college', 'school_or_district']) {
      const scores = scoreScorecard(withRow, answers(type))
      const explained = explainScorecard(withRow, answers(type), [])
      for (const score of ['audit', 'qualityOfLife', 'impact'] as const) expect(explained[score].final).toBeCloseTo(scores[score], 9)
    }
  })
})

describe('9.51.0: rows that count only after a given answer', () => {
  it('counts a row only when the other answer is one of its levels, the same in the scorer and the tray', () => {
    const config = loadScorecardConfig()
    const layer = JSON.parse(JSON.stringify(config.layer))
    layer.scores.impact.rows.push({ question: 'depth_of_need (when purpose is public_or_access)', derived: 'typed', onlyType: 'university_or_college',
      when: { part: 'impact', field: 'purpose_university_or_college', levels: ['public_or_access'], missing: 'none' },
      part: 'impact', field: 'depth_of_need', missing: 'commercial_or_other', levels: ['serious_need'], points: 1.5 })
    const withRow = { ...config, layer }
    const answers = (purpose: string) => ({ audit: { answered_by: 'hand', scored_by: 'worker' },
      impact: { organisation_type: 'university_or_college', purpose_university_or_college: purpose, depth_of_need: 'serious_need' }, qualityOfLife: {} }) as ScorecardAnswers
    const lift = (purpose: string) => scoreScorecard(withRow, answers(purpose)).impact - scoreScorecard(config, answers(purpose)).impact
    expect(lift('public_or_access')).toBeCloseTo(1.5, 1)
    expect(lift('private_research')).toBeCloseTo(0, 9)
    for (const purpose of ['public_or_access', 'private_research']) {
      const scores = scoreScorecard(withRow, answers(purpose))
      const explained = explainScorecard(withRow, answers(purpose), [])
      for (const score of ['audit', 'qualityOfLife', 'impact'] as const) expect(explained[score].final).toBeCloseTo(scores[score], 9)
    }
  })
})

describe('9.75.0: technology that saves lives or prevents grave harm (product_purpose Titanium)', () => {
  const GRAVE = 'saves_lives_or_prevents_grave_harm'
  const answers = (purpose: string, who: Record<string, string>) => ({ audit: { ...who, organisation_size: 'medium_100_to_999' },
    // 9.101.0: a type product_purpose is asked of (type_questions.json); 9.91.0: one the typed refit leaves alone.
    impact: { organisation_type: 'business_services', product_purpose: purpose }, qualityOfLife: {} }) as ScorecardAnswers
  const populations = { model: {}, hand: { answered_by: 'hand' }, worker: { answered_by: 'hand', scored_by: 'worker' } }

  it('scores above serves_public_good in every layer, by that layer\'s own top step, and leaves the other levels as they were', () => {
    const config = loadScorecardConfig()
    for (const [name, who] of Object.entries(populations)) {
      const at = (purpose: string) => scoreScorecard(config, answers(purpose, who)).impact
      const [grave, good, services, product] = [at(GRAVE), at('serves_public_good'), at('serves_public_services'), at('business_product')]
      expect(grave, name).toBeGreaterThan(good)
      expect(good, name).toBeGreaterThan(services)
      expect(services, name).toBeGreaterThan(product)
      // (Until 9.100.x a prior: the step from serves_public_services to serves_public_good once more. The one layer's pooled refit
      // of 9.101.0 fits the level's own points, so only its order is checked.)
    }
  })

  it('shows Titanium for the new level in the tray, and keeps every other level\'s medal', () => {
    const config = loadScorecardConfig()
    const who = populations.worker
    const step = (purpose: string) => explainScorecard(config, answers(purpose, who), []).impact.answers.find((s) => s.key === 'product_purpose')!
    expect(step(GRAVE).answer).toMatch(/^Titanium · /)
    expect(step('serves_public_good').answer).toMatch(/^Gold · /)
    expect(step('serves_public_services').answer).toMatch(/^Gold · /)
  })
})

describe('9.76.0: one matter counts once', () => {
  // A synthetic layer score: three finding questions, each costing against nothing found.
  const part = { rows: [
    { question: 'legal_severity', part: 'audit' as const, field: 'legal_severity', missing: 'missing', levels: ['serious'], points: -3 },
    { question: 'legal_status', part: 'audit' as const, field: 'legal_status', missing: 'missing', levels: ['settled'], points: -1 },
    { question: 'public_controversies', part: 'audit' as const, field: 'public_controversies', missing: 'missing', levels: ['major'], points: -2 },
  ] }
  const findings = (sources: [number, number, number]) => ({ audit: {
    legal_severity: 'serious', legal_severity_source: sources[0], legal_status: 'settled', legal_status_source: sources[1],
    public_controversies: 'major', public_controversies_source: sources[2] } }) as ScorecardAnswers

  it('adds back what the other questions citing the same item cost, keeping the costliest', () => {
    expect(destackGroups(part, findings([4, 4, 4]))).toEqual([{ item: '4', fields: ['legal_severity', 'legal_status', 'public_controversies'], kept: 'legal_severity', points: 3 }])
    expect(destackGroups(part, findings([4, 4, 7]))).toEqual([{ item: '4', fields: ['legal_severity', 'legal_status'], kept: 'legal_severity', points: 1 }])
    expect(destackGroups(part, findings([4, 5, 7]))).toEqual([])
    // Nothing found, or no citation: no matter to group.
    expect(destackGroups(part, { audit: { legal_severity: 'none_found', legal_severity_source: 4, legal_status: 'settled', legal_status_source: 4 } })).toEqual([])
    expect(destackGroups(part, { audit: { legal_severity: 'serious', legal_status: 'settled' } })).toEqual([])
  })

  it('9.102.0: an isolated legal pattern and an Impact matter tie citing the same item join the matter; a pattern of several does not', () => {
    const wide = { rows: [
      ...part.rows,
      { question: 'legal_pattern', part: 'audit' as const, field: 'legal_pattern', missing: 'missing', levels: ['isolated', 'several'], points: -1.5 },
      { question: 'matter_tie', part: 'impact' as const, field: 'matter_tie', missing: '~absent', levels: ['settled'], points: -2.5 },
    ] }
    const one = { audit: { legal_severity: 'serious', legal_severity_source: 4, legal_pattern: 'isolated', legal_pattern_source: 4 },
      impact: { matter_tie: 'settled', matter_tie_source: 4 } } as ScorecardAnswers
    // costs 3 (severity), 1.5 (pattern), 2.5 (tie): counted once at the costliest, 4 added back
    expect(destackGroups(wide, one)).toEqual([{ item: '4', fields: ['legal_severity', 'legal_pattern', 'matter_tie'], kept: 'legal_severity', points: 4 }])
    const several = { ...one, audit: { ...one.audit, legal_pattern: 'several' } } as ScorecardAnswers
    expect(destackGroups(wide, several)).toEqual([{ item: '4', fields: ['legal_severity', 'matter_tie'], kept: 'legal_severity', points: 2.5 }])
  })

  it('scores a matter once in the scorer and the tray, which shows it on a line of its own, and a second matter still costs', () => {
    const config = loadScorecardConfig()
    const answers = (sources: [number, number, number]) => ({ audit: { answered_by: 'hand', scored_by: 'worker', organisation_size: 'medium_100_to_999',
      legal_severity: 'serious', legal_severity_source: sources[0], legal_status: 'settled', legal_status_source: sources[1],
      public_controversies: 'major', public_controversies_source: sources[2] }, impact: { organisation_type: 'other' }, qualityOfLife: {} }) as ScorecardAnswers
    const one = scoreScorecard(config, answers([4, 4, 4]))
    const three = scoreScorecard(config, answers([4, 5, 7]))
    expect(one.audit).toBeGreaterThan(three.audit)
    for (const a of [answers([4, 4, 4]), answers([4, 5, 7])]) {
      const scores = scoreScorecard(config, a)
      const explained = explainScorecard(config, a, [])
      for (const score of ['audit', 'qualityOfLife', 'impact'] as const) {
        expect(explained[score].final).toBeCloseTo(scores[score], 9)
        const sum = explained[score].base + explained[score].answers.reduce((s, step) => s + step.points, 0) + explained[score].added.reduce((s, line) => s + line.points, 0)
        expect(sum, score).toBeCloseTo(explained[score].final, 6)
      }
    }
    expect(explainScorecard(config, answers([4, 4, 4]), []).audit.added.some((line) => /^Counted once, with item 4: /.test(line.label))).toBe(true)
    expect(explainScorecard(config, answers([4, 5, 7]), []).audit.added.some((line) => /^Counted once/.test(line.label))).toBe(false)
  })
})

describe('9.91.0: a type\'s own scale and intercept', () => {
  it('moves only that type\'s score, the same in the scorer and the tray', () => {
    const config = loadScorecardConfig()
    const layer = JSON.parse(JSON.stringify(config.layer))
    layer.scores.impact.typed = { ...(layer.scores.impact.typed ?? {}), university_or_college: { intercept: 2.0, scale: 1.0 } }
    layer.scores.audit.typed = { ...(layer.scores.audit.typed ?? {}), university_or_college: { scale: 1.1 } }
    const withTyped = { ...config, layer }
    const answers = (type: string) => ({ audit: { answered_by: 'hand', scored_by: 'worker' }, impact: { organisation_type: type },
      qualityOfLife: {} }) as ScorecardAnswers
    const university = scoreScorecard(withTyped, answers('university_or_college')).impact - scoreScorecard(config, answers('university_or_college')).impact
    const school = scoreScorecard(withTyped, answers('school_or_district')).impact - scoreScorecard(config, answers('school_or_district')).impact
    expect(university).toBeCloseTo(2.0, 1)
    expect(school).toBeCloseTo(0, 9)
    expect(scoreScorecard(withTyped, answers('school_or_district')).audit).toBeCloseTo(scoreScorecard(config, answers('school_or_district')).audit, 9)
    // The tray moves with the scorer (measured as the change, so the tray's own standing offset in this fixture cancels out).
    for (const type of ['university_or_college', 'school_or_district']) {
      const moved = scoreScorecard(withTyped, answers(type)), was = scoreScorecard(config, answers(type))
      const shown = explainScorecard(withTyped, answers(type), []), before = explainScorecard(config, answers(type), [])
      for (const score of ['audit', 'qualityOfLife', 'impact'] as const) expect(shown[score].final - before[score].final).toBeCloseTo(moved[score] - was[score], 6)
    }
  })
})

describe('9.114.0: an Affordable Access medal earns more in senior care and in home or disability care (typed medal rows)', () => {
  it('gives every medal level the same typed points, nothing found none, and counts only for its own type', () => {
    const config = loadScorecardConfig()
    const rows = config.layer!.scores.impact.rows.filter((r) => r.question.startsWith('affordable_access medal ('))
    expect(rows.map((r) => r.onlyType).sort()).toEqual(['home_or_disability_care', 'senior_or_long_term_care'])
    for (const r of rows) {
      expect(r.points).toBeGreaterThan(0)
      expect([...r.levels].sort()).toEqual(['bronze', 'gold', 'platinum', 'silver', 'titanium'])
      const at = (level: string, type = r.onlyType!) => ({ impact: { organisation_type: type, affordable_access: level } }) as ScorecardAnswers
      expect(layerValue(r, at('bronze'))).toBe('bronze')
      expect(r.levels).not.toContain(layerValue(r, at('none_found')))
      expect(layerValue(r, at('gold', 'hospital_or_health_system'))).toBe('n/a')
    }
  })
})

describe('9.116.0: a general-purpose government\'s purpose earns what its general-government purpose earns (two-field rows)', () => {
  const G = 'government_or_public_agency'
  const answers = (purpose: string, mandate: string) => ({ audit: { answered_by: 'hand', scored_by: 'worker' },
    impact: { organisation_type: G, purpose_government_or_public_agency: purpose, mandate_focus: mandate }, qualityOfLife: {} }) as ScorecardAnswers

  it('ties the two purposes in Impact for a general-purpose government only, and keeps care above general government elsewhere', () => {
    const config = loadScorecardConfig()
    const rows = config.layer!.scores.impact.rows.filter((r) => r.when?.field === 'purpose_government_or_public_agency' && r.field === 'mandate_focus' && r.onlyType === G)
    expect(rows.length).toBe(4)
    for (const r of rows) expect(r.levels).toEqual(['general_purpose_government'])
    const impact = (purpose: string, mandate: string) => scoreScorecard(config, answers(purpose, mandate)).impact
    for (const purpose of ['care_safety_net_or_education', 'public_works_or_environment', 'peace_and_de_escalation', 'enforcement_or_corrections']) {
      expect(impact(purpose, 'general_purpose_government'), purpose).toBeCloseTo(impact('general_government', 'general_purpose_government'), 6)
    }
    expect(impact('care_safety_net_or_education', 'single_protective_mission')).toBeGreaterThan(impact('general_government', 'single_protective_mission') + 1)
    // Not a government: the row never counts.
    const other = (mandate: string) => ({ ...answers('care_safety_net_or_education', mandate), impact: { ...answers('care_safety_net_or_education', mandate).impact, organisation_type: 'human_services_nonprofit' } }) as ScorecardAnswers
    expect(scoreScorecard(config, other('general_purpose_government')).impact).toBeCloseTo(scoreScorecard(config, other('single_protective_mission')).impact, 9)
  })

  it('explains the score exactly, and shows each other mandate and purpose at the score it gives (the `when` field scored again)', () => {
    const config = loadScorecardConfig()
    for (const purpose of ['care_safety_net_or_education', 'general_government']) {
      for (const mandate of ['general_purpose_government', 'single_protective_mission']) {
        const given = answers(purpose, mandate)
        const scores = scoreScorecard(config, given)
        const explained = explainScorecard(config, given, [])
        for (const score of ['audit', 'qualityOfLife', 'impact'] as const) expect(explained[score].final).toBeCloseTo(scores[score], 9)
        const matrix = scorecardMatrix(config, given).impact.rows
        for (const option of matrix.find((r) => r.key === 'mandate_focus')?.options ?? []) {
          if (option.chosen || option.score === undefined || option.value === 'none') continue
          expect(option.score, `${purpose} ${mandate}: ${option.value}`).toBeCloseTo(scoreScorecard(config, answers(purpose, option.value)).impact, 6)
        }
        for (const option of matrix.find((r) => r.key === 'purpose_government_or_public_agency')?.options ?? []) {
          if (option.chosen || option.score === undefined || option.value === 'none') continue
          expect(option.score, `${purpose} ${mandate}: ${option.value}`).toBeCloseTo(scoreScorecard(config, answers(option.value, mandate)).impact, 6)
        }
      }
    }
  })
})

describe('9.117.0: the clean record\'s ladder in software, membership bodies and construction', () => {
  it('keeps clean above a routine record, and a routine record above any other finding, by at least the margin', () => {
    const config = loadScorecardConfig()
    const audit = config.layer!.scores.audit.rows
    const cleanPooled = audit.filter((r) => r.derived === 'handClean' && !r.onlyType).reduce((s, r) => s + r.points, 0)
    for (const type of ['software_or_internet', 'membership_or_professional_body']) {
      const rung = audit.find((r) => r.derived === 'routineRecord' && r.onlyType === type)!
      expect(rung, type).toBeTruthy()
      const clean = cleanPooled + audit.filter((r) => r.derived === 'handClean' && r.onlyType === type).reduce((s, r) => s + r.points, 0)
      expect(rung.points).toBeGreaterThan(0)
      expect(rung.points).toBeLessThanOrEqual(clean - 0.3 + 1e-9)
    }
    const giveBack = audit.find((r) => r.derived === 'handClean' && r.onlyType === 'construction_or_real_estate')!
    expect(giveBack.points).toBeLessThan(0)
    expect(cleanPooled + giveBack.points).toBeGreaterThanOrEqual(0.3)
  })
})
