import { readFileSync, rmSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, describe, expect, it, vi } from 'vitest'

const queueDir = vi.hoisted(() => {
  const dir = `${process.env.TMPDIR ?? '/tmp'}/scorecard-answers-test-${process.pid}-${Date.now()}`
  process.env.AI_BATCH_DIR = dir
  return dir
})

const unified = await import('../SearchCompanyAiUnified.js')
const { citedSources, getEmployerScorecard, saveEmployerScorecard, summaryProvenance } = await import('./EmployerScorecardStore.js')
const { default: scrapedEmployerCache, getOrCreateEmployer } = await import('../../scraping/core/ScrapedEmployerCache.js')
const { getCacheDb } = await import('../../database/connection.js')
const { evidenceSources, gateAnswers, loadScorecardConfig, scoreScorecard } = await import('./CompanyScorecard.js')
const { displayScore } = await import('./DisplayLayer.js')

const fixture = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'v8_parity.json'), 'utf8')) as {
  cases: Array<{ employer: string; evidenceCount: number; rubric: Record<string, unknown>; expected: Record<string, any> }>
}
const EMPLOYER = `Scorecard Test Co ${process.pid}`

afterAll(() => {
  rmSync(queueDir, { recursive: true, force: true })
  getCacheDb().prepare('DELETE FROM scraped_employer_cache WHERE employer_key = ?').run(EMPLOYER.toLowerCase())
})

function answerFor(testCase: (typeof fixture.cases)[number]) {
  const evidence = Array.from({ length: testCase.evidenceCount }, (_, i) => `[${i + 1}] example${i + 1}.org: Page ${i + 1} — Text <https://example${i + 1}.org/page>`)
  const prompt = `The prompt\n\n## Research evidence\nIntro\n### What the employer is\n${evidence.join('\n')}\n`
  const answer = JSON.stringify({
    identified: true,
    rubric: testCase.rubric,
    location_fallback: 'Portland, Oregon, United States',
    audit: { summary: `Registered and stable [1]. A citation to nothing [${testCase.evidenceCount + 5}].`, companyQuality: 99, redFlags: 1 },
    impact: { impactSummary: 'Serves the community [2].', impactScore: 12 },
    qualityOfLife: { employeeQualityOfLifeSummary: 'Staff describe mixed experiences [1, 2].', employeeQualityOfLifeScore: 50 },
  })
  return { task: 'company-ai' as const, key: EMPLOYER.toLowerCase(), employerName: EMPLOYER, promptVersion: '8.0', prompt, answer }
}

/** The scorecard's scores for a case, gated with its prompt's evidence as the apply path gates them. (v6 reads the evidence:
 * these stand-in pages aren't review sites, so the case's review numbers don't count. The gate's parity with
 * python/scorecard.py is CompanyScorecard.test.ts's.) */
function expectedFor(testCase: (typeof fixture.cases)[number]) {
  const config = loadScorecardConfig()
  const { answers } = gateAnswers(config, testCase.rubric as never, testCase.evidenceCount, evidenceSources(answerFor(testCase).prompt), new Date(), { agency: false })
  return scoreScorecard(config, answers)
}

describe('prompt 8.0 answers (the employer scorecard)', () => {
  it('scores an employer from its scorecard, not the model’s own numbers, and keeps the scorecard and its sources', () => {
    const testCase = fixture.cases.find((c) => c.evidenceCount >= 3 && c.expected.penalties.length > 0) ?? fixture.cases[0]
    const expected = expectedFor(testCase)
    expect(unified.applyCompanyAiBatchAnswer(answerFor(testCase))).toBeNull()

    const employer = getOrCreateEmployer({ company_name: EMPLOYER } as never)
    expect(employer.promptVersion).toBe('8.0')
    expect(employer.ai_score).toBe(Math.round(expected.audit))
    expect(employer.ai_impact_score).toBe(Math.round(expected.impact))
    expect(employer.employeeQualityOfLifeScore).toBe(Math.round(expected.qualityOfLife))
    // Citation markers pointing at no evidence item are removed; real ones stay for the hover links.
    expect(employer.ai_summary).toBe('Registered and stable [1]. A citation to nothing.')
    expect(employer.employeeQualityOfLifeSummary).toBe('Staff describe mixed experiences [1, 2].')

    // The shown audit is the scorecard's, not an average with a red-flag score.
    // Shown through the display layer (DisplayLayer.ts, 2026-10-17); the underlying score is the scorecard's.
    const effective = unified.getEffectiveUnifiedCompanyAiScores(employer)
    expect(effective.auditScore).toBe(displayScore('audit', Math.round(expected.audit)))
    expect(unified.getEffectiveUnifiedCompanyAiScores(employer, { raw: true }).auditScore).toBe(Math.round(expected.audit))
    const shown = unified.getCurrentCompanyAiScores({ company_name: EMPLOYER } as never)
    expect(shown.auditScore).toBe(displayScore('audit', Math.round(expected.audit)))

    const scorecard = getEmployerScorecard(EMPLOYER.toLowerCase())
    expect(scorecard?.scores.penalties).toEqual(expected.penalties)
    expect(scorecard?.sources).toHaveLength(testCase.evidenceCount)
    expect(scorecard?.sources[0]).toMatchObject({ n: 1, domain: 'example1.org', url: 'https://example1.org/page' })
    expect(scorecard?.direct?.companyQuality).toBe(99)
  })

  it('scores stored scorecards again when the scoring changes, without asking the model', async () => {
    const testCase = fixture.cases.find((c) => c.evidenceCount >= 3) ?? fixture.cases[0]
    const expected = expectedFor(testCase)
    expect(unified.applyCompanyAiBatchAnswer(answerFor(testCase))).toBeNull()
    const key = EMPLOYER.toLowerCase()
    // As if scored before the soft ceiling: other stored scores, shown on the employer too.
    const stored = getEmployerScorecard(key)!
    saveEmployerScorecard(key, { ...stored, scores: { ...stored.scores, audit: 100, impact: 100 } })
    const employer = getOrCreateEmployer({ company_name: EMPLOYER } as never)
    scrapedEmployerCache.setCachedEmployer({ ...employer, ai_score: 100, ai_impact_score: 100 }, { quiet: true })

    expect(await unified.rescoreStoredScorecards()).toBeGreaterThanOrEqual(1)
    const rescored = getOrCreateEmployer({ company_name: EMPLOYER } as never)
    expect(rescored.ai_score).toBe(Math.round(expected.audit))
    expect(rescored.ai_impact_score).toBe(Math.round(expected.impact))
    expect(getEmployerScorecard(key)?.scores.audit).toBeCloseTo(expected.audit, 6)
    // Nothing left to change the second time.
    expect(await unified.rescoreStoredScorecards()).toBe(0)
    // A server still on the previous scoring wrote its old scores back over the employer: they're put right too.
    scrapedEmployerCache.setCachedEmployer({ ...rescored, ai_score: 100 }, { quiet: true })
    expect(await unified.rescoreStoredScorecards()).toBeGreaterThanOrEqual(1)
    expect(getOrCreateEmployer({ company_name: EMPLOYER } as never).ai_score).toBe(Math.round(expected.audit))
  })

  it('gives the citation popovers only the sources the summaries cite', () => {
    const testCase = fixture.cases.find((c) => c.evidenceCount >= 3) ?? fixture.cases[0]
    expect(unified.applyCompanyAiBatchAnswer(answerFor(testCase))).toBeNull()
    const employer = getOrCreateEmployer({ company_name: EMPLOYER } as never)
    const sources = citedSources(employer.name, [String(employer.ai_summary), String(employer.employeeQualityOfLifeSummary)])
    expect(sources?.map((source) => source.n)).toEqual([1, 2])
    expect(sources?.[1]).toMatchObject({ domain: 'example2.org', url: 'https://example2.org/page' })
    expect(citedSources(employer.name, ['No markers here.'])).toBeUndefined()
    // The line under the summaries: the day they were written and the prompt.
    expect(summaryProvenance(employer.name, [String(employer.ai_summary)])).toEqual({ evaluatedAt: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/), promptVersion: '8.0' })
    expect(summaryProvenance(employer.name, ['', ''])).toBeUndefined()
  })

  it('refuses answers to prompt versions it does not score', () => {
    const answer = { ...answerFor(fixture.cases[0]), promptVersion: '9.9' }
    expect(unified.applyCompanyAiBatchAnswer(answer)).toMatch(/not one this server scores/)
  })
})
