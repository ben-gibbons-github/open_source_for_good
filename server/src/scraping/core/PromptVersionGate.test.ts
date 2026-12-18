import { afterEach, describe, expect, it } from 'vitest';
import type { ScrapedEmployer } from './ScrapedEmployer.js';
import { meetsMinimumPromptVersion, minimumCompanyAiPromptVersion } from './PromptVersionGate.js';
import { getEffectiveUnifiedCompanyAiScores } from '../../searching/SearchCompanyAiUnified.js';
import { buildJobAiPayload } from '../../searching/searchMain/metrics.js';

afterEach(() => {
  delete process.env.COMPANY_AI_MIN_PROMPT_VERSION;
});

function employer(promptVersion: string): ScrapedEmployer {
  return {
    name: 'Acme', promptVersion, ai_score: 70, ai_red_flag_score: 10, ai_impact_score: 60, employeeQualityOfLifeScore: 55,
    ai_summary: 'Audit summary', ai_red_flag_summary: '', ai_impact_summary: 'Impact summary', employeeQualityOfLifeSummary: 'QoL summary',
  } as ScrapedEmployer;
}

describe('minimum company-AI prompt version', () => {
  it('is 8.0 unless COMPANY_AI_MIN_PROMPT_VERSION says otherwise', () => {
    expect(minimumCompanyAiPromptVersion()).toBe(8);
    process.env.COMPANY_AI_MIN_PROMPT_VERSION = '7.0';
    expect(minimumCompanyAiPromptVersion()).toBe(7);
  });

  it('treats older answers as no answers: no scores, no summaries', () => {
    expect(meetsMinimumPromptVersion(employer('7.0'))).toBe(false);
    expect(meetsMinimumPromptVersion(employer(''))).toBe(false);
    expect(getEffectiveUnifiedCompanyAiScores(employer('7.0'))).toMatchObject({ auditScore: 0, impactScore: 0, qualityOfLifeScore: 0 });
    const payload = buildJobAiPayload({ company_name: 'Acme', scrapedEmployer: employer('7.0') } as never)!;
    expect(payload.audit).toMatchObject({ hasData: false, summary: '' });
    expect(payload.impact).toMatchObject({ hasData: false, summary: '' });
    expect(payload.qualityOfLife).toMatchObject({ hasData: false, summary: '' });
  });

  // Skipped in Open Source for Good: it needs the medal-scoring layer (server/prompts/company_ai_v8/layer.json, 15 MB) that was left out of the copy.
  it.skip('shows current answers, and older ones again when the minimum is rolled back', () => {
    expect(getEffectiveUnifiedCompanyAiScores(employer('8.0'))).toMatchObject({ auditScore: 70, impactScore: 60, qualityOfLifeScore: 55 });
    process.env.COMPANY_AI_MIN_PROMPT_VERSION = '7.0';
    expect(meetsMinimumPromptVersion(employer('7.0'))).toBe(true);
    expect(getEffectiveUnifiedCompanyAiScores(employer('7.0')).auditScore).toBeGreaterThan(0);
    expect(buildJobAiPayload({ company_name: 'Acme', scrapedEmployer: employer('7.0') } as never)!.impact.summary).toBe('Impact summary');
  });
});
