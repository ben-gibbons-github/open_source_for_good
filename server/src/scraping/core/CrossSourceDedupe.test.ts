import { describe, expect, it } from 'vitest';

import {
  buildCrossSourceFingerprint,
  dedupeJobsAcrossSources,
  normalizeCompanyForDedupe,
  normalizeTitleForDedupe,
} from './CrossSourceDedupe.js';
import type { ScrapedJob } from './ScrapedJob.js';

function job(source: string, overrides: Partial<ScrapedJob> = {}): ScrapedJob {
  return {
    name: 'Senior Software Engineer',
    company_name: 'Acme Inc.',
    location: 'Berlin, Germany',
    remote: 'Unknown',
    location_lon: 0,
    location_lat: 0,
    description: '',
    type: 'Full-time',
    source,
    source_url: `https://${source.toLowerCase()}.example/${Math.random()}`,
    posted: '2026-09-01',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
    ...overrides,
  };
}

describe('cross-source dedupe normalization', () => {
  it('ignores legal suffixes, accents, and gender markers', () => {
    expect(normalizeCompanyForDedupe('Acme GmbH')).toBe(normalizeCompanyForDedupe('ACME'));
    expect(normalizeCompanyForDedupe('Café Holdings Ltd.')).toBe('cafe');
    expect(normalizeTitleForDedupe('Backend Entwickler (m/w/d)')).toBe('backend entwickler');
  });

  it('skips placeholder companies', () => {
    expect(buildCrossSourceFingerprint(job('Adzuna', { company_name: 'Adzuna Employer' }))).toBeNull();
  });
});

describe('dedupeJobsAcrossSources', () => {
  it('keeps the employer ATS copy over aggregator re-listings', () => {
    const ats = job('Greenhouse', { company_name: 'Acme' });
    const aggregator = job('Jooble', { company_name: 'ACME Inc', location: 'Berlin' });
    const unrelated = job('Jooble', { name: 'Designer' });

    const result = dedupeJobsAcrossSources([
      ['Jooble', [aggregator, unrelated]],
      ['Greenhouse', [ats]],
    ]);

    expect(result.jobs).toEqual([unrelated, ats]);
    expect(result.removedByComponent.get('Jooble')).toBe(1);
  });

  it('never collapses identical titles within one source', () => {
    const first = job('Workday');
    const second = job('Workday');
    const result = dedupeJobsAcrossSources([['Workday', [first, second]]]);
    expect(result.jobs).toHaveLength(2);
    expect(result.removedCount).toBe(0);
  });

  it('keeps roles in different cities', () => {
    const berlin = job('Greenhouse');
    const london = job('Jooble', { location: 'London, UK' });
    expect(dedupeJobsAcrossSources([['Greenhouse', [berlin]], ['Jooble', [london]]]).jobs).toHaveLength(2);
  });
});
