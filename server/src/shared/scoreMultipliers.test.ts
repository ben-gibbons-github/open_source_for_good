import { describe, expect, it } from 'vitest'
import { BASE_MULTIPLIERS, DEFAULT_USER_MULTIPLIERS, effectiveMultiplier } from './scoreMultipliers.js'
import { auditWeightOf, freshWeightOf, impactWeightOf, locationWeightOf, qualityOfLifeWeightOf, resumeWeightOf, salaryWeightOf } from '../searching/searchMain/resumeWeight.js'

// the owner, 2026-12-12: resume x2, impact x1, quality of life x1, fresh x1, location x2, salary x0.5, stacking with the visitor's multiplier,
// which defaults to 1 for every score (salary included); one shared source for the server and the client.
describe('the score multipliers', () => {
  it('has the built-in bases the owner set', () => {
    expect(BASE_MULTIPLIERS).toEqual({ resume: 2, impact: 1, qualityOfLife: 1, fresh: 1, location: 2, audit: 1, salary: 0.5 })
  })

  it('has a visitor default of 1x for every score, salary included', () => {
    for (const value of Object.values(DEFAULT_USER_MULTIPLIERS)) expect(value).toBe(1)
  })

  it('counts a default visitor at the bases (salary 0.5 x 1)', () => {
    expect(resumeWeightOf({ resume: 1 })).toBe(2)
    expect(impactWeightOf({ impact: 1 })).toBe(1)
    expect(qualityOfLifeWeightOf({ qualityOfLife: 1 })).toBe(1)
    expect(freshWeightOf({ fresh: 1 })).toBe(1)
    expect(locationWeightOf({ location: 1 })).toBe(2)
    expect(auditWeightOf({ audit: 1 })).toBe(1)
    expect(salaryWeightOf({ salary: 1 })).toBe(0.5)
  })

  it('stacks the visitor\'s multiplier on the base', () => {
    expect(resumeWeightOf({ resume: 3 })).toBe(6)
    expect(locationWeightOf({ location: 0.5 })).toBe(1)
    expect(salaryWeightOf({ salary: 2 })).toBe(1)
    expect(impactWeightOf({ impact: 0 })).toBe(0)
    expect(effectiveMultiplier('salary', 4)).toBe(2)
  })

  it('uses the default multiplier when a search sends none, except salary, which then does not count', () => {
    expect(resumeWeightOf(undefined)).toBe(2)
    expect(locationWeightOf({})).toBe(2)
    expect(salaryWeightOf(undefined)).toBe(0)
    expect(salaryWeightOf({})).toBe(0)
  })
})
