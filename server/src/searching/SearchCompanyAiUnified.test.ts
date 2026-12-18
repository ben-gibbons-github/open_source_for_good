import { describe, expect, it, vi } from 'vitest'
import type { ScrapedJob } from '../scraping/core/ScrapedJob.js'

// Prompt 7.0's template and parsing (8.0, the default, is tested in scorecard/).
vi.hoisted(() => {
  process.env.COMPANY_AI_PROMPT_VERSION = '7.0'
  process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0'
})
import {
  buildUnifiedCompanyAiPrompt,
  getEffectiveUnifiedCompanyAiScores,
  getUnifiedScoreOffsets,
  parseUnifiedCompanyAiResponse,
  UNIFIED_COMPANY_AI_PROMPT_VERSION,
} from './SearchCompanyAiUnified.js'

function makeJob(): ScrapedJob {
  return {
    name: 'Software Engineer',
    company_name: 'Example Company',
    location: 'Unknown',
    remote: 'Unknown',
    location_lon: 0,
    location_lat: 0,
    description: 'Build useful software.',
    type: 'Full-time',
    source: 'Test',
    source_url: 'https://example.com/job',
    posted: '2026-08-18',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
  }
}

describe('unified company AI location fallback', () => {
  it('requests location_fallback in prompt version 7.0', () => {
    const prompt = buildUnifiedCompanyAiPrompt(makeJob())

    expect(UNIFIED_COMPANY_AI_PROMPT_VERSION).toBe('7.0')
    expect(prompt).toContain('"location_fallback": "string"')
    expect(prompt).toContain('where this specific job can be performed')
  })

  it('parses location_fallback from a new response', () => {
    const parsed = parseUnifiedCompanyAiResponse(JSON.stringify({
      location_fallback: 'Toronto, Ontario, Canada',
      audit: { summary: 'Summary', companyQuality: 75, redFlags: 10 },
      impact: { impactSummary: 'Impact', impactScore: 60 },
      qualityOfLife: { employeeQualityOfLifeSummary: 'QoL', employeeQualityOfLifeScore: 70 },
    }))

    expect(parsed?.location_fallback).toBe('Toronto, Ontario, Canada')
  })

  it('accepts legacy responses without location_fallback', () => {
    const parsed = parseUnifiedCompanyAiResponse(JSON.stringify({
      audit: { summary: 'Legacy summary', companyQuality: 70, redFlags: 20 },
      impact: { impactSummary: 'Legacy impact', impactScore: 50 },
      qualityOfLife: { employeeQualityOfLifeSummary: 'Legacy QoL', employeeQualityOfLifeScore: 60 },
    }))

    expect(parsed?.location_fallback).toBe('')
  })

  it('applies configured score offsets for prompt version 7.0', () => {
    const employer = {
      name: 'Example Company',
      ai_summary: 'Summary',
      ai_red_flag_summary: 'Red flags',
      ai_score: 70,
      ai_red_flag_score: 25,
      ai_impact_summary: 'Impact',
      ai_impact_score: 60,
      employeeQualityOfLifeSummary: 'QoL',
      employeeQualityOfLifeScore: 50,
      promptVersion: '7.0',
    }

    expect(getUnifiedScoreOffsets('7.0')).toEqual({
      audit: 2,
      impact: 5,
      qualityOfLife: 10,
    })

    expect(getEffectiveUnifiedCompanyAiScores(employer)).toMatchObject({
      promptVersion: '7.0',
      auditScore: 72,
      redFlagScore: 25,
      impactScore: 65,
      qualityOfLifeScore: 60,
      offsets: {
        audit: 2,
        impact: 5,
        qualityOfLife: 10,
      },
    })
  })

  it('does not apply score offsets for non-7.0 prompt versions', () => {
    const employer = {
      name: 'Legacy Company',
      ai_summary: 'Summary',
      ai_red_flag_summary: 'Red flags',
      ai_score: 42,
      ai_red_flag_score: 30,
      ai_impact_summary: 'Impact',
      ai_impact_score: 33,
      employeeQualityOfLifeSummary: 'QoL',
      employeeQualityOfLifeScore: 25,
      promptVersion: '6.0',
    }

    expect(getUnifiedScoreOffsets('6.0')).toEqual({
      audit: 0,
      impact: 0,
      qualityOfLife: 0,
    })

    expect(getEffectiveUnifiedCompanyAiScores(employer)).toMatchObject({
      promptVersion: '6.0',
      auditScore: 42,
      redFlagScore: 30,
      impactScore: 33,
      qualityOfLifeScore: 25,
    })
  })
})

describe('unified company AI employer context', () => {
  it("gives the employer's website and its own description, so a shared name isn't mistaken", () => {
    const job = { ...makeJob(), company_name: 'Zero Homes', source_url: 'https://jobs.lever.co/zerohomes/1',
      description: 'About Zero Homes Zero Homes builds all-electric homes in Denver. Learn more at www.zerohomes.io.\n\nAbout the role You will sell homes.' }
    const prompt = buildUnifiedCompanyAiPrompt(job)
    expect(prompt).toContain("- Employer's website: zerohomes.io")
    expect(prompt).toContain('- How the job ad describes the employer: "Zero Homes builds all-electric homes in Denver. Learn more at www.zerohomes.io."')
  })

  it('leaves no blank line when the ad says nothing about the employer', () => {
    const prompt = buildUnifiedCompanyAiPrompt({ ...makeJob(), company_name: 'Nobody Knows Ltd Test', source_url: 'https://jobs.example.org/1', description: 'Pay is $40 an hour.' })
    expect(prompt).toMatch(/- Job posting URL: https:\/\/jobs\.example\.org\/1 \(source: Test\)\n\nSeveral companies can share a name/)
  })
})

describe('unified company AI response repair', () => {
  const answer = (summary: string) => [
    'Here is the report:',
    '```json',
    '{',
    '  "location_fallback": "Remote",',
    `  "audit": { "summary": "${summary}", "companyQuality": 70, "redFlags": 10 },`,
    '  "impact": { "impactSummary": "Makes "useful" things.", "impactScore": 40 },',
    '  "qualityOfLife": { "employeeQualityOfLifeSummary": "Reviews call it "thrown into the deep end," at times.", "employeeQualityOfLifeScore": 55 }',
    '}',
    '```',
  ].join('\n')

  it('recovers answers with unescaped quotes inside strings', () => {
    const parsed = parseUnifiedCompanyAiResponse(answer('Hiring is described as "picky" and slow.'))

    expect(parsed?.audit.summary).toBe('Hiring is described as "picky" and slow.')
    expect(parsed?.impact.impactSummary).toBe('Makes "useful" things.')
    expect(parsed?.qualityOfLife.employeeQualityOfLifeSummary).toBe('Reviews call it "thrown into the deep end," at times.')
  })

  it('still rejects prose answers', () => {
    expect(parseUnifiedCompanyAiResponse('I could not identify the company "RET" in Rotterdam, NY.')).toBeNull()
  })
})

