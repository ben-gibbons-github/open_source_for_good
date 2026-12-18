import { readFileSync, rmSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { afterAll, afterEach, describe, expect, it, vi } from 'vitest'
import type { ScrapedJob } from '../../scraping/core/ScrapedJob.js'

// Prompt 8.0 live (LLM_BATCH_ASYNC_ENABLED=false): research first, then one JSON-mode call, scored by the scorecard.
// The research itself is EmployerResearch.test.ts's; here it and the model are stand-ins.
const queueDir = vi.hoisted(() => {
  process.env.LLM_BATCH_ASYNC_ENABLED = 'false'
  process.env.COMPANY_AI_PROMPT_VERSION = '8.0'
  const dir = `${process.env.TMPDIR ?? '/tmp'}/live-scorecard-test-${process.pid}-${Date.now()}`
  process.env.AI_BATCH_DIR = dir
  return dir
})
const askGeminiNoSearch = vi.fn()
const askGeminiWithSearch = vi.fn()
const isGeminiCreditsExhausted = vi.fn(() => false)
const researchCompanyAiPrompt = vi.fn()
vi.mock('../../llms/AskLLM.js', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../llms/AskLLM.js')>()),
  askGeminiNoSearch: (...args: unknown[]) => askGeminiNoSearch(...args),
  askGeminiWithSearch: (...args: unknown[]) => askGeminiWithSearch(...args),
  isGeminiCreditsExhausted: () => isGeminiCreditsExhausted(),
}))
vi.mock('./EmployerResearch.js', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./EmployerResearch.js')>()),
  researchCompanyAiPrompt: (...args: unknown[]) => researchCompanyAiPrompt(...args),
}))

const { COMPANY_AI_MODEL, runUnifiedCompanyAiAsync, UNIFIED_COMPANY_AI_PROMPT_VERSION } = await import('../SearchCompanyAiUnified.js')
const { getEmployerScorecard } = await import('./EmployerScorecardStore.js')
const { default: scrapedEmployerCache, getOrCreateEmployer } = await import('../../scraping/core/ScrapedEmployerCache.js')
const { clearEmployerAiFailure } = await import('../../database/CacheDatabase.js')
const { evidenceSources, gateAnswers, loadScorecardConfig, scoreScorecard } = await import('./CompanyScorecard.js')

const fixture = JSON.parse(readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'v8_parity.json'), 'utf8')) as {
  cases: Array<{ evidenceCount: number; rubric: Record<string, unknown>; expected: Record<string, any> }>
}
const testCase = fixture.cases.find((c) => c.evidenceCount >= 3) ?? fixture.cases[0]
const runId = `${process.pid}${Date.now()}`
const companies: string[] = []

function makeJob(company: string): ScrapedJob {
  companies.push(company)
  return {
    name: 'Care Worker', company_name: company, location: 'Portland, OR', remote: 'No', location_lon: 0, location_lat: 0,
    description: 'Support people at home.', type: 'Full-time', source: 'Test', source_url: `https://example.com/${encodeURIComponent(company)}`,
    posted: '2026-09-30', impact_number: 0, audit_number: 0, audit_text: '', tags: [],
  }
}

function researched(prompt: string) {
  const evidence = Array.from({ length: testCase.evidenceCount }, (_, i) => `[${i + 1}] example${i + 1}.org: Page ${i + 1} — Text <https://example${i + 1}.org/page>`)
  return {
    prompt: `${prompt}\n\n## Research evidence\nIntro\n### What the employer is\n${evidence.join('\n')}\n`,
    stats: { requests: 4, results: 30, irrelevant: 5, optedOut: 0, duplicates: 1, kept: testCase.evidenceCount, searchCost: 0.004, publicFacts: 0, publicAlarms: 0 },
  }
}

/** The scorecard's scores for the answer, gated with the sent prompt's evidence as the apply path gates them (v6: these
 * stand-in pages aren't review sites, so the case's review numbers don't count). */
function scored(prompt: string) {
  const config = loadScorecardConfig()
  const { answers } = gateAnswers(config, testCase.rubric as never, testCase.evidenceCount, evidenceSources(prompt), new Date(), { agency: false })
  return scoreScorecard(config, answers)
}

const ANSWER = JSON.stringify({
  identified: true,
  rubric: testCase.rubric,
  location_fallback: 'Portland, Oregon, United States',
  audit: { summary: 'Registered and stable [1].', companyQuality: 99, redFlags: 1 },
  impact: { impactSummary: 'Serves the community [2].', impactScore: 12 },
  qualityOfLife: { employeeQualityOfLifeSummary: 'Staff describe mixed experiences [1, 2].', employeeQualityOfLifeScore: 50 },
})

afterEach(() => {
  askGeminiNoSearch.mockReset()
  askGeminiWithSearch.mockReset()
  researchCompanyAiPrompt.mockReset()
  isGeminiCreditsExhausted.mockReset()
  isGeminiCreditsExhausted.mockReturnValue(false)
  for (const company of companies.splice(0)) {
    clearEmployerAiFailure(company.toLowerCase())
    scrapedEmployerCache.deleteCachedEmployerByName(company)
  }
})
afterAll(() => rmSync(queueDir, { recursive: true, force: true }))

describe('prompt 8.0 live', () => {
  it('is the default prompt, and runs live when batch mode is off', () => {
    expect(UNIFIED_COMPANY_AI_PROMPT_VERSION).toBe('8.0')
  })

  it('researches, asks once in JSON mode and scores the employer from its scorecard', async () => {
    const company = `Live Scorecard Co ${runId}`
    researchCompanyAiPrompt.mockImplementation(async (prompt: string) => researched(prompt))
    askGeminiNoSearch.mockImplementation(async (questions: string[]) => [{ question: questions[0], answer: ANSWER }])

    const job = makeJob(company)
    expect(await runUnifiedCompanyAiAsync(job)).toEqual({ queuedForBatch: false })

    const [basePrompt, employerName] = researchCompanyAiPrompt.mock.calls[0]
    expect(employerName).toBe(company)
    expect(basePrompt).toContain(`- Company: ${company}`)
    expect(basePrompt).toContain('- A job it is hiring for: "Care Worker"')
    const sent = researched(basePrompt).prompt
    expect(askGeminiNoSearch).toHaveBeenCalledWith([sent], expect.objectContaining({
      model: COMPANY_AI_MODEL, promptVersion: '8.0', logExchange: false, responseSchema: expect.objectContaining({ type: 'OBJECT' }),
    }))
    expect(askGeminiWithSearch).not.toHaveBeenCalled()

    const employer = getOrCreateEmployer(job)
    const expected = scored(sent)
    expect(employer.promptVersion).toBe('8.0')
    expect(employer.ai_score).toBe(Math.round(expected.audit))
    expect(employer.ai_impact_score).toBe(Math.round(expected.impact))
    expect(employer.employeeQualityOfLifeScore).toBe(Math.round(expected.qualityOfLife))
    expect(employer.ai_summary).toBe('Registered and stable [1].')
    const scorecard = getEmployerScorecard(company.toLowerCase())
    expect(scorecard?.sources).toHaveLength(testCase.evidenceCount)
    expect(scorecard?.direct?.companyQuality).toBe(99)
  })

  it('asks nothing of the model when the searches fail', async () => {
    researchCompanyAiPrompt.mockRejectedValue(new Error('PARALLEL_API_KEY is not set in server/.env'))
    const result = await runUnifiedCompanyAiAsync(makeJob(`No Search Co ${runId}`))
    expect(result.error).toContain('PARALLEL_API_KEY')
    expect(askGeminiNoSearch).not.toHaveBeenCalled()
  })

  it('pays for no searches once Gemini credits are used up', async () => {
    isGeminiCreditsExhausted.mockReturnValue(true)
    const result = await runUnifiedCompanyAiAsync(makeJob(`No Credits Co ${runId}`))
    expect(result.error).toContain('credits')
    expect(researchCompanyAiPrompt).not.toHaveBeenCalled()
    expect(askGeminiNoSearch).not.toHaveBeenCalled()
  })

  it('reports an employer the model could not identify', async () => {
    researchCompanyAiPrompt.mockImplementation(async (prompt: string) => researched(prompt))
    askGeminiNoSearch.mockResolvedValue([{ question: 'q', answer: JSON.stringify({ ...JSON.parse(ANSWER), identified: false }) }])
    const result = await runUnifiedCompanyAiAsync(makeJob(`Unknown Co ${runId}`))
    expect(result.error).toContain('could not identify')
  })
})
