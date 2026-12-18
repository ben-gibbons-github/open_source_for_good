import { describe, expect, it } from 'vitest';

import type { ScrapedEmployer } from './ScrapedEmployer.js';
import scrapedEmployerCache, { ScrapedEmployerCache } from './ScrapedEmployerCache.js';
import { employerHasAnyAiData } from './EmployerNameAlias.js';
import { buildJobAiPayload } from '../../searching/searchMain/metrics.js';

// These tests cover answers from prompts before 8.0: no minimum prompt version (PromptVersionGate.ts).
process.env.COMPANY_AI_MIN_PROMPT_VERSION = '0'

function employer(name: string, fields: Partial<ScrapedEmployer> = {}): ScrapedEmployer {
  return {
    name,
    ai_summary: '',
    ai_red_flag_summary: '',
    ai_score: 0,
    ai_red_flag_score: 0,
    ai_impact_summary: '',
    ai_impact_score: 0,
    employeeQualityOfLifeScore: 0,
    employeeQualityOfLifeSummary: '',
    ...fields,
  };
}

const run = Math.random().toString(36).slice(2, 8);

describe('employer cache backed by SQLite', () => {
  it('keeps only facts in memory and reads full records from the database when asked', () => {
    const name = `Quorvex Solar Cooperative ${run}`;
    scrapedEmployerCache.setCachedEmployer(employer(name, {
      ai_summary: 'Builds community solar.', ai_score: 80, ai_impact_score: 90, ai_impact_summary: 'Clean energy.',
      employeeQualityOfLifeScore: 70, employeeQualityOfLifeSummary: 'Good benefits.', promptVersion: '7.0', aiPrompt: 'PROMPT-1',
    }));

    // A fresh cache knows the employer has AI data, and reads the record itself on demand.
    const fresh = new ScrapedEmployerCache();
    expect(fresh.aiEmployerCount).toBeGreaterThan(0);
    const record = fresh.getCachedEmployerByName(name.toUpperCase());
    expect(record).toMatchObject({ name, ai_summary: 'Builds community solar.', ai_impact_score: 90, promptVersion: '7.0' });
    expect(record?.aiPrompt).toBeUndefined();
    expect(fresh.getEmployerAiPrompt(name)).toBe('PROMPT-1');

    // Saving a record read without its prompt keeps the stored prompt.
    fresh.setCachedEmployer({ ...record!, ai_score: 85 });
    expect(new ScrapedEmployerCache().getCachedEmployerByName(name)?.ai_score).toBe(85);
    expect(fresh.getEmployerAiPrompt(name)).toBe('PROMPT-1');
  });

  it('answers for companies without AI data from their bare row, or not at all on hot paths', () => {
    const name = `Plainfield Hardware Depot ${run}`;
    scrapedEmployerCache.setCachedEmployer(employer(name));
    expect(scrapedEmployerCache.hasEmployer(name)).toBe(true);
    expect(scrapedEmployerCache.getCachedEmployerByName(name)).toMatchObject({ name, ai_score: 0, promptVersion: '1.0' });
    expect(scrapedEmployerCache.getEmployerWithAiDataByName(name)).toBeNull();
    expect(scrapedEmployerCache.getCachedEmployerByName(`Never Seen Company ${run}`)).toBeNull();
  });

  it('hands out score-only records that still know which summaries exist', () => {
    const name = `Tidewater Legal Aid ${run}`;
    scrapedEmployerCache.setCachedEmployer(employer(name, { ai_impact_summary: 'Free legal help for tenants.', location_fallback: 'Norfolk, VA' }));
    const scoresOnly = new ScrapedEmployerCache().getEmployerScoresByName(name)!;
    expect(scoresOnly).toMatchObject({ name, ai_impact_score: 0, ai_impact_summary: '', location_fallback: 'Norfolk, VA', promptVersion: '1.0' });
    expect(employerHasAnyAiData(scoresOnly)).toBe(true);
    const rankingPayload = buildJobAiPayload({ scrapedEmployer: scoresOnly } as never)!;
    expect(rankingPayload.impact).toEqual({ hasData: true, score: 0, summary: '' });
    const fullPayload = buildJobAiPayload({ scrapedEmployer: scrapedEmployerCache.getEmployerWithAiDataByName(name) } as never)!;
    expect(fullPayload.impact.summary).toBe('Free legal help for tenants.');
    expect(scrapedEmployerCache.getEmployerScoresByName(`Plain Nobody ${run}`)).toBeNull();
  });

  it('resolves another spelling to the record with AI data', () => {
    const withData = `Brightwave Robotics ${run} Inc.`;
    scrapedEmployerCache.setCachedEmployer(employer(withData, { ai_score: 60, ai_summary: 'Warehouse robots.' }));
    scrapedEmployerCache.setCachedEmployer(employer(`Brightwave Robotics ${run}`));
    expect(scrapedEmployerCache.getCachedEmployerByName(`Brightwave Robotics ${run}`)?.name).toBe(withData);
    expect(scrapedEmployerCache.getEmployerWithAiDataByName(`BRIGHTWAVE ROBOTICS ${run} LLC`)?.name).toBe(withData);
  });
});
