// Every medal shown (2026-10-25, the owner): for every organisation type, every medal question the type is asked appears in the
// tray the user sees (even at its Baseline), every level is listed, and the only hidden levels are the pinned ones
// (MedalVisibility.ts). Reads the live configuration only (no database).
import { describe, expect, it } from 'vitest'
import { loadScorecardConfig } from './CompanyScorecard.js'
import { getTypeQuestions } from './ScoreLayer.js'
import { REMOVED_FROM_TRAY, scorecardMatrix, SCORE_NAMES } from './CompanyScorecard.js'
import { scoreScorecard } from './CompanyScorecard.js'
import { KNOWN_HIDDEN_LEVELS, listedTypes, levelsMissing, missingFromTray, sampleAnswersAll, sampleAnswersBare, unpinnedHiddenLevels, expectedTrayKeys, positiveFields } from './MedalVisibility.js'

const config = loadScorecardConfig()
const typeQuestions = getTypeQuestions()!
const types = listedTypes(typeQuestions)

describe('every medal shown in the tray', () => {
  it('lists every medal question for every organisation type, with both samples (asked conditions hold, and not)', () => {
    expect(types.length).toBeGreaterThan(40)
    const failures: string[] = []
    for (const type of types) {
      for (const answers of [sampleAnswersAll(type), sampleAnswersBare(type)]) {
        for (const line of missingFromTray(config, type, answers, typeQuestions)) failures.push(`${type}: ${line}`)
      }
    }
    expect(failures.slice(0, 30)).toEqual([])
  }, 900_000)

  it('the six counted as medals are asked and shown for their types', () => {
    const six: Record<string, string> = {
      care_owners: 'hospital_or_health_system',
      agency_standing: 'staffing_or_recruiting',
      change_delivered_per_person: 'human_services_nonprofit',
      early_stage_climate_technology: 'climate_or_clean_energy',
      iucn_member_or_red_list_work: 'conservation_or_animal_welfare',
      public_beyond_members: 'membership_or_professional_body',
    }
    for (const [key, type] of Object.entries(six)) {
      const answers = sampleAnswersAll(type)
      const expected = expectedTrayKeys(config, type, answers, typeQuestions).impact
      expect(expected, `${type} asks ${key}`).toContain(key)
    }
    expect(positiveFields(config).has('change_delivered_per_person')).toBe(true)
  })

  it('lists every level of every medal question (the Baseline included), except the pinned hidden ones', () => {
    const failures = new Set<string>()
    for (const type of types) {
      for (const line of levelsMissing(config, type, sampleAnswersAll(type))) failures.add(line)
    }
    expect([...failures].slice(0, 30)).toEqual([])
  }, 900_000)

  it('hides only the levels pinned in KNOWN_HIDDEN_LEVELS (the owner decides any other)', () => {
    expect(unpinnedHiddenLevels(config)).toEqual([])
    expect(KNOWN_HIDDEN_LEVELS).toEqual({ environment: ['severe'] })
  })

  it('accessibility is removed from the tray (the owner, 2026-10-25) and no score moves', () => {
    expect(REMOVED_FROM_TRAY).toEqual(['accessibility'])
    for (const type of types) {
      const answers = sampleAnswersAll(type)
      const matrix = scorecardMatrix(config, answers)
      for (const score of SCORE_NAMES) expect(matrix[score].rows.some((row) => row.key === 'accessibility'), `${type} ${score}`).toBe(false)
      expect(matrix.impact.final).toBeCloseTo(scoreScorecard(config, answers).impact, 6)
    }
  }, 900_000)
})
