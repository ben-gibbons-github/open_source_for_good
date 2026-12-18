import { describe, expect, it } from 'vitest'
import { EmployerImpactCategory } from '../EmployerImpactCategory.js'
import { getEmployerBadgeSlotRank } from './SearchEmployers.js'

describe('getEmployerBadgeSlotRank', () => {
  it('orders primary matches before secondary, tertiary, and unmatched employers', () => {
    const prioritized = EmployerImpactCategory.ClimateEnergyAnimalWelfare
    const other = EmployerImpactCategory.HealthMedTechMentalCare
    const employers = [
      { name: 'Unmatched', employerImpactCategories: [other] },
      { name: 'Tertiary', employerImpactCategories: [other, other, prioritized] },
      { name: 'Primary high score', employerImpactCategories: [prioritized] },
      { name: 'Secondary', employerImpactCategories: [other, prioritized] },
      { name: 'Primary low score', employerImpactCategories: [prioritized, other] },
    ]

    const ranked = [...employers].sort((left, right) => (
      getEmployerBadgeSlotRank(left, prioritized) - getEmployerBadgeSlotRank(right, prioritized)
    ))

    expect(ranked.map(({ name }) => name)).toEqual([
      'Primary high score',
      'Primary low score',
      'Secondary',
      'Tertiary',
      'Unmatched',
    ])
  })
})