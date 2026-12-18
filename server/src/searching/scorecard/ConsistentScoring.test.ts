import { describe, expect, it } from 'vitest'
import { scorecardCategory, scorecardMatrix, loadScorecardConfig, scoreScorecard, typeQuestionList, type ScorecardAnswers, type ScoreName } from './CompanyScorecard.js'
import { getTypeQuestions } from './ScoreLayer.js'
import { breathe } from './scoringLockTray.js'

/**
 * 9.101.0, one scoring per category (the owner, 2026-10-22: "all employers in the same category get the same set of medals
 * applied to them: and that categorization gets explicitly stated at the top of the medal window ... Consistent & fair
 * evaluations need to be one of the pillars of the system"). For every organisation type: the same answers score the same
 * whoever wrote them (a model, a Claude session, a scoring worker), and every employer of the type sees the same questions in
 * its medals tray (its type's own and those asked of every employer), whatever it answered.
 */
const config = loadScorecardConfig()
const SCORES: ScoreName[] = ['audit', 'qualityOfLife', 'impact']
const types = Object.keys(getTypeQuestions()?.types ?? {})
const WRITERS = {
  model: {},
  hand: { answered_by: 'hand' },
  worker: { answered_by: 'hand', scored_by: 'worker' },
} as const

/** A rich answer of a type: a legal matter, ratings, medals, the type's own questions at their first level and the every-employer questions. */
function rich(type: string, writer: keyof typeof WRITERS): ScorecardAnswers {
  const own = getTypeQuestions()!.types[type].questions
  const levels = (field: string) => Object.keys(config.layer?.labels?.questions[field]?.names ?? {})
  return {
    audit: { ...WRITERS[writer], organisation_size: 'large_1000_plus', ownership_structure: 'nonprofit_or_charity', legal_severity: 'serious',
      legal_status: 'settled', legal_pattern: 'several', allegation_gravity: 'harm_to_people', legal_severity_source: 3, legal_status_source: 3,
      allegation_gravity_source: 3, worker_protection: 'notable', worker_protection_source: 4 },
    qualityOfLife: { review_rating: 3.8, recommend_pct: 71, compensation: 'average' },
    impact: { organisation_type: type, reach: 'gold', essential_needs: 'silver', job_kind: 'hourly_frontline', labour_relations: 'none_shown',
      depth_of_need: 'serious_need', entity_kind: 'independent',
      ...Object.fromEntries(own.map((field) => [field, levels(field)[0] ?? 'none'])) },
  } as unknown as ScorecardAnswers
}

/** An answer holding another type's questions (as a re-typed stored answer can): they must neither score nor show. */
function withOtherTypes(type: string): ScorecardAnswers {
  const answers = rich(type, 'model')
  for (const [other, info] of Object.entries(getTypeQuestions()!.types)) {
    if (other === type) continue
    for (const field of info.questions) {
      if (getTypeQuestions()!.types[type].questions.includes(field)) continue
      const levels = Object.keys(config.layer?.labels?.questions[field]?.names ?? {})
      if (levels.length) answers.impact[field] = levels[0]
    }
  }
  return answers
}

const keys = (answers: ScorecardAnswers) => {
  const matrix = scorecardMatrix(config, answers, [])
  // The set of questions (the tray orders them by what this employer's answers earn, so the order may differ).
  return Object.fromEntries(SCORES.map((score) => [score, matrix[score].rows.map((row) => row.key).sort()]))
}
const sorted = (list: Record<ScoreName, string[]>) => Object.fromEntries(SCORES.map((score) => [score, [...list[score]].sort()]))

describe('9.101.0: one scoring per category', () => {
  it('has the types of type_questions.json, each with a name, a plural and a group', () => {
    expect(types.length).toBeGreaterThanOrEqual(50)
    for (const type of types) {
      const info = getTypeQuestions()!.types[type]
      expect(info.name && info.plural && info.group).toBeTruthy()
    }
    for (const type of ['museum_library_or_heritage', 'education_services', 'advocacy_or_policy', 'membership_or_professional_body', 'emergency_medical_or_rescue_services']) expect(types).toContain(type)
  })

  it('scores the same answers the same whoever wrote them, for every type', () => {
    const problems: string[] = []
    for (const type of types) {
      const [model, hand, worker] = (['model', 'hand', 'worker'] as const).map((writer) => scoreScorecard(config, rich(type, writer)))
      if (JSON.stringify(hand) !== JSON.stringify(model) || JSON.stringify(worker) !== JSON.stringify(model)) problems.push(type)
    }
    expect(problems).toEqual([])
  }, 120_000)

  it('lists the same questions in the tray for every writer and every answer of a type: the type\'s list', async () => {
    const problems: string[] = []
    for (const type of types) {
      await breathe()
      const expected = JSON.stringify(sorted(typeQuestionList(config, type)))
      const variants: Array<[string, ScorecardAnswers]> = [
        ...(['model', 'hand', 'worker'] as const).map((writer): [string, ScorecardAnswers] => [writer, rich(type, writer)]),
        ['other types\' fields', withOtherTypes(type)],
        ['a recognition', { ...rich(type, 'hand'), tags: [{ tag: config.tags[0] }] } as ScorecardAnswers],
        ['nothing answered', { audit: {}, qualityOfLife: {}, impact: { organisation_type: type } }],
      ]
      for (const [label, answers] of variants) if (JSON.stringify(keys(answers)) !== expected) problems.push(`${type} (${label})`)
    }
    expect(problems).toEqual([])
  }, 1_800_000)

  it('lists no question asked only of another type, and never marks a question not relevant', async () => {
    const asked = new Map<string, Set<string>>()
    for (const [type, info] of Object.entries(getTypeQuestions()!.types)) for (const field of info.questions) asked.set(field, (asked.get(field) ?? new Set()).add(type))
    const problems: string[] = []
    for (const type of types) {
      await breathe()
      const matrix = scorecardMatrix(config, withOtherTypes(type), [])
      for (const score of SCORES) {
        for (const row of matrix[score].rows) {
          if (row.relevant === false) problems.push(`${type} ${score} ${row.key}: not relevant`)
          const only = asked.get(row.key)
          if (only && !only.has(type)) problems.push(`${type} ${score} ${row.key}: another type's question`)
        }
      }
    }
    expect(problems).toEqual([])
  }, 1_800_000)

  it('states the category and the number of questions, the same for every employer of the type', () => {
    const matrix = scorecardMatrix(config, rich('hospital_or_health_system', 'worker'), [])
    const category = scorecardCategory(rich('hospital_or_health_system', 'worker'), matrix)
    expect(category).toMatchObject({ type: 'hospital_or_health_system', name: 'Hospital or health system', group: 'Care' })
    const list = typeQuestionList(config, 'hospital_or_health_system')
    expect(category.questions).toBe(new Set(SCORES.flatMap((score) => list[score])).size)
    expect(category.questions).toBeGreaterThan(20)
  })
})
