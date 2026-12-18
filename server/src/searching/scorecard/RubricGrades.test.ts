import { afterEach, describe, expect, it } from 'vitest'
import type { ScrapedEmployer } from '../../scraping/ScrapedEmployer.js'
import { getEffectiveUnifiedCompanyAiScores } from '../SearchCompanyAiUnified.js'
import { rubricGradeCount, rubricGradeOf, rubricGradeOfSpelling, setRubricGradesForTesting, type RubricGrade } from './RubricGrades.js'
import { isUnloadedEmployer, setUnloadedEmployersForTesting, unloadedEmployerKeys } from './UnloadedEmployers.js'

const grade = (over: Partial<RubricGrade> = {}): RubricGrade => ({
  impact: 80, qol: 70, org: 61, overall: 73, hide: 0, version: '1.0.0', rubricHash: 'abc', why: 'test', source: 'existing_summaries',
  pipelineVersion: '9.129.0', gradedAt: 1, ...over,
})
const employer = (name: string, over: Record<string, unknown> = {}) => ({
  name, promptVersion: '8.0', ai_score: 40, ai_red_flag_score: 7, ai_impact_score: 30, employeeQualityOfLifeScore: 20, ...over,
}) as unknown as ScrapedEmployer

afterEach(() => {
  setRubricGradesForTesting(null)
  setUnloadedEmployersForTesting(null)
  delete process.env.RUBRIC_SCORES
})

describe('rubric grades replace the medal-derived scores', () => {
  it('shows the graded numbers for a graded employer: Org Health is the audit score, no layer on top', () => {
    setRubricGradesForTesting({ 'acme corp': grade() })
    const s = getEffectiveUnifiedCompanyAiScores(employer('  ACME Corp '))
    expect(s.impactScore).toBe(80)
    expect(s.qualityOfLifeScore).toBe(70)
    expect(s.auditScore).toBe(61)
    expect(s.redFlagScore).toBe(7)
    expect(getEffectiveUnifiedCompanyAiScores(employer('Acme Corp'), { raw: true }).impactScore).toBe(80)
  })

  it('leaves an employer without a grade on its stored scores', () => {
    setRubricGradesForTesting({ 'acme corp': grade() })
    const s = getEffectiveUnifiedCompanyAiScores(employer('Other Co', { ai_score: 0, ai_impact_score: 0, employeeQualityOfLifeScore: 0 }))
    expect(s.impactScore).toBe(0)
    expect(rubricGradeOf('Other Co')).toBeUndefined()
  })

  it('gives a graded employer its grade even when its prompt is older than the minimum', () => {
    setRubricGradesForTesting({ 'acme corp': grade({ impact: 66 }) })
    expect(getEffectiveUnifiedCompanyAiScores(employer('Acme Corp', { promptVersion: '7.0' })).impactScore).toBe(66)
  })

  it('RUBRIC_SCORES=0 switches the grades off', () => {
    setRubricGradesForTesting({ 'acme corp': grade() })
    process.env.RUBRIC_SCORES = '0'
    expect(rubricGradeOf('Acme Corp')).toBeUndefined()
    expect(getEffectiveUnifiedCompanyAiScores(employer('Acme Corp')).impactScore).not.toBe(80)
  })

  it('does not leave a graded employer out for an out-of-date pipeline version', () => {
    setRubricGradesForTesting({ 'acme corp': grade() })
    setUnloadedEmployersForTesting(['acme corp', 'old co'])
    expect(isUnloadedEmployer('acme corp')).toBe(false)
    expect(isUnloadedEmployer('old co')).toBe(true)
    expect([...unloadedEmployerKeys()]).toEqual(['old co'])
  })

  it('gives a spelling of a graded company the company\'s grade (the server groups spellings as one employer)', () => {
    setRubricGradesForTesting({ 'redwood materials': grade({ impact: 70 }) })
    expect(rubricGradeOfSpelling('Redwood Materials Inc.')?.impact).toBe(70)
    expect(rubricGradeOfSpelling('Redwood Materials, Inc.')?.impact).toBe(70)
    expect(rubricGradeOfSpelling('Redwood Mining')).toBeUndefined()
    expect(rubricGradeOfSpelling('Red')).toBeUndefined()
    // the hot path (every employer a search ranks) matches exactly and never normalises a name
    expect(rubricGradeOf('Redwood Materials Inc.')).toBeUndefined()
    expect(rubricGradeOf('REDWOOD MATERIALS ')?.impact).toBe(70)
  })

  it('counts the grades', () => {
    setRubricGradesForTesting({ a: grade(), b: grade() })
    expect(rubricGradeCount()).toBe(2)
  })
})
