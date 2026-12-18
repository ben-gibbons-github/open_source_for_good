import { describe, expect, it } from 'vitest'
import { buildResumeSuggestions, resumeTitlePhrases } from './ResumeSuggestions.js'

const TITLES: Record<string, { display: string; score: number }> = {
  'registered nurse': { display: 'Registered Nurse', score: 90_000 },
  'charge nurse': { display: 'Charge Nurse', score: 4_000 },
  'nurse with': { display: 'Nurse with', score: 300 },
  'patient care': { display: 'Patient Care', score: 5_000 },
  'rare nurse': { display: 'Rare Nurse', score: 3 },
  nurse: { display: 'Nurse', score: 200_000 },
}
const lookup = (key: string) => TITLES[key]
const RESUME = 'Registered Nurse, BSN\nCharge nurse on night shifts. Worked as a nurse with physicians on patient care. Rare nurse.'

describe('resumeTitlePhrases', () => {
  it('finds the titles the résumé names, holding a title word, never on a joining word or too rare', () => {
    expect(resumeTitlePhrases(RESUME, lookup, new Set(['nurse']))).toEqual(['Registered Nurse', 'Charge Nurse'])
  })
})

describe('buildResumeSuggestions', () => {
  it('puts named titles first, then completions the résumé fully holds (one of a word set), then title words of 4+ letters', () => {
    const completions = (word: string) => (word === 'nurse' ? ['Nurse Practitioner', 'Nurse Shifts', 'Shifts Nurse'] : [])
    expect(buildResumeSuggestions(RESUME, ['nurse', 'rn'], lookup, completions)).toEqual(['Registered Nurse', 'Charge Nurse', 'Nurse Shifts', 'Nurse'])
  })
})
