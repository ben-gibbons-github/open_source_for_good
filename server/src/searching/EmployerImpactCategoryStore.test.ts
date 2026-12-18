import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import path from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { chipCategoriesForTiles, clearsImpactBadgeBar, getEmployerImpactCategoriesForJob, setImpactCategoriesFileForTesting } from './EmployerImpactCategoryStore.js'

describe('category tiles read chips only together with the impact badge bar (owner, 2026-10-25)', () => {
  const chips = ['health_medtech_mental_care', 'none', 'education_skills_opportunity']
  it('a low-impact employer with matching chips does not appear under the tile', () => {
    const low = { audit: 80, impact: 5, qualityOfLife: 80 }
    expect(clearsImpactBadgeBar(low)).toBe(false)
    expect(chipCategoriesForTiles(chips, clearsImpactBadgeBar(low))).toEqual([])
  })
  it('an employer that clears the bar shows its chips (never none)', () => {
    const high = { audit: 95, impact: 100, qualityOfLife: 95 }
    expect(clearsImpactBadgeBar(high)).toBe(true)
    const shown = chipCategoriesForTiles(chips, true)
    expect(shown).not.toContain('none')
    expect(shown.length).toBeGreaterThan(0)
  })
  it('the bar reads the user-facing scores it is given (userFacingScoresOf does the display layer and the balance)', () => {
    // 2026-10-26: the bar takes the scores visitors see; a stored row goes through userFacingScoresOf first (the same function as an employer's).
    expect(clearsImpactBadgeBar({ audit: 60, impact: 54, qualityOfLife: 60 })).toBe(false)
    expect(clearsImpactBadgeBar({ audit: 80, impact: 60, qualityOfLife: 80 })).toBe(false)
    expect(clearsImpactBadgeBar({ audit: 95, impact: 71, qualityOfLife: 95 })).toBe(true)
  })
  it('the tile bar is its own bar (9.125.0): an employer that clears the impact badge bar (55 / 70) can miss the tiles', () => {
    // Impact 60 and average 71.7 clear the badge bar; the tiles need Impact 70.82 and an average of 85.82.
    expect(clearsImpactBadgeBar({ audit: 75, impact: 60, qualityOfLife: 80 })).toBe(false)
    expect(clearsImpactBadgeBar({ audit: 85, impact: 85.82, qualityOfLife: 86.82 })).toBe(true)
    expect(clearsImpactBadgeBar({ audit: 85, impact: 85.82, qualityOfLife: 85.82 })).toBe(false)
    expect(clearsImpactBadgeBar({ audit: 95, impact: 70.5, qualityOfLife: 95 })).toBe(false)
  })
})

describe('the category map is built by the apply layer and read from its file (2026-11-05, server health)', () => {
  afterEach(() => setImpactCategoriesFileForTesting(null))
  it('the server reads the layer\'s file and does not scan the scorecards', () => {
    const file = path.join(mkdtempSync(path.join(tmpdir(), 'cats-')), 'impact_categories.json')
    writeFileSync(file, JSON.stringify({ builtAt: 1, count: 2, categories: { 'acme clinic': ['health_medtech_mental_care'], 'junk co': ['not_a_category'] } }))
    setImpactCategoriesFileForTesting(file)
    expect(getEmployerImpactCategoriesForJob({ company_name: 'ACME Clinic' })).toEqual(['health_medtech_mental_care'])
    expect(getEmployerImpactCategoriesForJob({ company_name: 'Junk Co' })).toEqual([])      // an unknown label is dropped
    expect(getEmployerImpactCategoriesForJob({ company_name: 'Nobody Inc' })).toEqual([])
  })
})
