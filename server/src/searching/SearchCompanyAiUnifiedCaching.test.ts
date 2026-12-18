import { afterEach, describe, expect, it, vi } from 'vitest'

import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'

// These tests cover live calls with prompt 7.0 (Gemini's own search); batch mode queues requests instead, and prompt
// 8.0 (the default) researches first (scorecard/LiveScorecard.test.ts).
vi.hoisted(() => {
  process.env.LLM_BATCH_ASYNC_ENABLED = 'false'
  process.env.COMPANY_AI_PROMPT_VERSION = '7.0'
  process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0'
})
const askGeminiWithSearch = vi.fn()
vi.mock('../llms/AskLLM.js', () => ({ askGeminiWithSearch: (...args: unknown[]) => askGeminiWithSearch(...args), DEFAULT_GEMINI_MODEL: 'test-model' }))

const { applyCompanyAiBatchAnswer, runUnifiedCompanyAiAsync, UNIFIED_COMPANY_AI_PROMPT_VERSION } = await import('./SearchCompanyAiUnified.js')
const { clearEmployerAiFailure } = await import('../database/CacheDatabase.js')
const { default: scrapedEmployerCache } = await import('../scraping/core/ScrapedEmployerCache.js')

const VALID_ANSWER = JSON.stringify({
  location_fallback: 'Remote',
  audit: { summary: 'Audit summary', companyQuality: 70, redFlags: 10 },
  impact: { impactSummary: 'Impact summary', impactScore: 50 },
  qualityOfLife: { employeeQualityOfLifeSummary: 'QoL summary', employeeQualityOfLifeScore: 60 },
})

const companies: string[] = []
function makeJob(company: string): ScrapedJob {
  companies.push(company)
  return {
    name: 'Software Engineer', company_name: company, location: 'Remote', remote: 'Remote', location_lon: 0, location_lat: 0,
    description: 'Build things.', type: 'Full-time', source: 'Test', source_url: `https://example.com/${encodeURIComponent(company)}`,
    posted: '2026-09-01', impact_number: 0, audit_number: 0, audit_text: '', tags: [],
  }
}

describe('runUnifiedCompanyAiAsync caching and backoff', () => {
  const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`

  afterEach(() => {
    askGeminiWithSearch.mockReset()
    for (const company of companies.splice(0)) {
      clearEmployerAiFailure(company.toLowerCase())
      scrapedEmployerCache.deleteCachedEmployerByName(company)
    }
  })

  it('stops paying for an employer after two unusable answers, and a re-roll still asks', async () => {
    askGeminiWithSearch.mockResolvedValue([{ question: 'q', answer: 'I could not identify this company.' }])
    const company = `Unknowable ${runId}`

    expect((await runUnifiedCompanyAiAsync(makeJob(company))).error).toContain('Failed to parse')
    expect((await runUnifiedCompanyAiAsync(makeJob(company))).error).toContain('Failed to parse')
    expect((await runUnifiedCompanyAiAsync(makeJob(company))).error).toContain('skipped')
    expect(askGeminiWithSearch).toHaveBeenCalledTimes(2)

    askGeminiWithSearch.mockResolvedValue([{ question: 'q', answer: VALID_ANSWER }])
    const reroll = await runUnifiedCompanyAiAsync(makeJob(company), false, true, { bypassLlmCache: true, ignoreFailureBackoff: true })
    expect(reroll.error).toBeUndefined()
    expect(askGeminiWithSearch).toHaveBeenCalledTimes(3)
    expect(askGeminiWithSearch.mock.calls[2][1]).toMatchObject({ skipCacheRead: true })

    // The success cleared the backoff: the employer now just has data.
    expect((await runUnifiedCompanyAiAsync(makeJob(company))).error).toBeUndefined()
    expect(askGeminiWithSearch).toHaveBeenCalledTimes(3)
  })

  it('does not count transient errors toward the backoff', async () => {
    askGeminiWithSearch.mockRejectedValue(new Error('Gemini request failed (503): overloaded'))
    const company = `Flaky ${runId}`

    for (let attempt = 0; attempt < 3; attempt += 1) {
      expect((await runUnifiedCompanyAiAsync(makeJob(company))).error).toContain('503')
    }
    expect(askGeminiWithSearch).toHaveBeenCalledTimes(3)
    expect(askGeminiWithSearch.mock.calls[0][1]).toMatchObject({ skipCacheRead: undefined })
  })

  it("saves a batch answer to the employer as a live answer is, and refuses one to another prompt version", () => {
    const company = `Batched ${runId}`
    const answer = { task: 'company-ai' as const, key: company.toLowerCase(), employerName: company, prompt: 'prompt', answer: VALID_ANSWER }
    expect(applyCompanyAiBatchAnswer({ ...answer, promptVersion: '1.0' })).toContain('prompt version')
    expect(scrapedEmployerCache.getCachedEmployerByName(company)?.ai_summary ?? '').toBe('')

    expect(applyCompanyAiBatchAnswer({ ...answer, promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION })).toBeNull()
    expect(scrapedEmployerCache.getCachedEmployerByName(company)).toMatchObject({ ai_summary: 'Audit summary', ai_impact_summary: 'Impact summary', promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION })
    expect(applyCompanyAiBatchAnswer({ ...answer, answer: 'I could not identify this company.', promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION })).toBe('unparseable answer')
  })

  it('takes a JSON-mode "identified": false as final: no scores, and no retry until the cooldown', async () => {
    const company = `Director of Sales ${runId}`
    const unidentified = JSON.stringify({ identified: false, location_fallback: '', audit: { summary: 'Employer could not be identified.', companyQuality: 0, redFlags: 0 },
      impact: { impactSummary: 'Employer could not be identified.', impactScore: 0 }, qualityOfLife: { employeeQualityOfLifeSummary: 'Employer could not be identified.', employeeQualityOfLifeScore: 0 } })
    const answer = { task: 'company-ai' as const, key: company.toLowerCase(), employerName: company, prompt: 'prompt', answer: unidentified, promptVersion: UNIFIED_COMPANY_AI_PROMPT_VERSION }
    expect(applyCompanyAiBatchAnswer(answer)).toBeNull()
    expect(scrapedEmployerCache.getCachedEmployerByName(company)?.ai_summary ?? '').toBe('')
    const { isEmployerAiBackedOff } = await import('./EmployerAiFailureBackoff.js')
    expect(isEmployerAiBackedOff(company.toLowerCase())).toBe(true)
  })
})
