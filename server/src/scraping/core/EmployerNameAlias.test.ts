import { afterEach, describe, expect, it } from 'vitest';

import type { ScrapedEmployer } from './ScrapedEmployer.js';
import scrapedEmployerCache from './ScrapedEmployerCache.js';
import { canonicalEmployerName, isBetterAliasEmployer } from './EmployerNameAlias.js';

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

describe('canonicalEmployerName', () => {
  it.each([
    ['Chime Financial, Inc', 'Chime Financial'],
    ['A.O. Smith Corp.', 'A. O. Smith'],
    ['Ōura', 'Oura'],
    ['PerZukunft Arbeitsvermittlung GmbH & Co. KG', 'PerZukunft Arbeitsvermittlung GmbH&Co.KG'],
    ['PerZukunft Arbeitsvermittlung GmbH & Co. KG', 'PerZukunft Arbeitsvermittlung'],
    ['University of California, San Francisco', 'University of California - San Francisco'],
    ['The J.M. Smucker Co.', 'J.M. Smucker'],
    ['HackerRank Careers', 'HackerRank'],
  ])('treats "%s" and "%s" as one company', (left, right) => {
    expect(canonicalEmployerName(left)).toBe(canonicalEmployerName(right));
    expect(canonicalEmployerName(left)).not.toBe('');
  });

  it.each([
    ['Penny Lane', 'Pennylane SAS'],
    ['Johnson & Johnson', 'Johnson'],
    ['Rocket Lab', 'Rocketlab'],
  ])('keeps "%s" and "%s" apart', (left, right) => {
    expect(canonicalEmployerName(left)).not.toBe(canonicalEmployerName(right));
  });

  it('does not alias names too short or non-Latin to compare safely', () => {
    expect(canonicalEmployerName('HP Inc')).toBe('');
    expect(canonicalEmployerName('AIM Company')).toBe('');
    expect(canonicalEmployerName('株式会社メルカリ')).toBe('');
  });

  it('prefers the more complete, newer-prompt record', () => {
    const audited = employer('Acme', { ai_summary: 'ok', ai_impact_summary: 'ok', employeeQualityOfLifeSummary: 'ok', promptVersion: '7.0' });
    const legacy = employer('Acme Inc', { ai_summary: 'ok', ai_impact_summary: 'ok', employeeQualityOfLifeSummary: 'ok', promptVersion: '3.0' });
    expect(isBetterAliasEmployer(audited, legacy)).toBe(true);
    expect(isBetterAliasEmployer(employer('Acme LLC'), audited)).toBe(false);
  });
});

describe('ScrapedEmployerCache alias lookup', () => {
  const suffix = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
  const auditedName = `Aliastest ${suffix} Holdings`;

  afterEach(() => {
    scrapedEmployerCache.deleteCachedEmployerByName(auditedName);
    scrapedEmployerCache.deleteCachedEmployerByName(`${auditedName}, Inc.`);
  });

  it('returns the audited record for another spelling that has no AI data', () => {
    scrapedEmployerCache.setCachedEmployer(employer(auditedName, { ai_summary: 'Audited', ai_score: 70, promptVersion: '7.0' }));
    scrapedEmployerCache.setCachedEmployer(employer(`${auditedName}, Inc.`));

    expect(scrapedEmployerCache.getCachedEmployerByName(`${auditedName}, Inc.`)?.ai_summary).toBe('Audited');
    expect(scrapedEmployerCache.getCachedEmployerByName(`${auditedName} LLC`)?.name).toBe(auditedName);
  });
});
