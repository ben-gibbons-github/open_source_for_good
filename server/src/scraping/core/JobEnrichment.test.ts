import { afterEach, describe, expect, it } from 'vitest';
import { applyJobEnrichmentSwitches, enrichScrapedJob, reenrichScrapedJob, stripJobEnrichment } from './JobEnrichment.js';
import { experienceYearsFromText, MAX_JOB_META_TAGS, normalizeJobMetaTags, seniorityFromTitle } from './JobMetaTags.js';
import type { ScrapedJob } from './ScrapedJob.js';

function job(overrides: Partial<ScrapedJob> = {}): ScrapedJob {
  return {
    name: 'Nurse', company_name: 'Acme', location: 'Denver, CO', remote: 'No', location_lat: 0, location_lon: 0,
    description: '', type: 'Full-time', source: 'Test', source_url: 'https://example.com/1', posted: '2026-09-01',
    impact_number: 0, audit_number: 0, audit_text: '', tags: [], ...overrides,
  };
}

describe('seniorityFromTitle', () => {
  it.each([
    ['Senior Registered Nurse', 'senior'],
    ['Sr. Accountant', 'senior'],
    ['Head of Operations', 'director'],
    ['Director of Nursing', 'director'],
    ['Vice President, Finance', 'executive'],
    ['Chief Financial Officer', 'executive'],
    ['Store Manager', 'manager'],
    ['Shift Supervisor', 'manager'],
    ['Team Lead - Warehouse', 'lead'],
    ['Principal Software Engineer', 'lead'],
    ['Elementary School Principal', 'director'],
    ['Summer Intern', 'intern'],
    ['Werkstudent Marketing (m/w/d)', 'intern'],
    ['Junior Paralegal', 'entry'],
    ['Engineer I', 'entry'],
    ['Nurse II - Nights', 'mid'],
    ['Senior Engineer II', 'senior'],
    ['Principal Platform Software Engineer', 'lead'],
    ['Data Scientist Principal, AI Development', 'lead'],
    ['Assistant Principal', 'director'],
    ['Principal - Lincoln Elementary', 'director'],
    ['CFO', 'executive'],
    ['Assistant Vice President, Operations', 'executive'],
  ])('%s -> %s', (title, level) => {
    expect(seniorityFromTitle(title)).toBe(level);
  });

  it.each(['Personal Assistant, CEO', 'Student Success Coach', 'Registered Nurse', 'Case Manager', 'Product Manager', 'Medical Assistant', 'IV Therapy Nurse', 'Truck Driver'])('%s has no level', (title) => {
    expect(seniorityFromTitle(title)).toBeNull();
  });
});

describe('experienceYearsFromText', () => {
  it('reads required years', () => {
    expect(experienceYearsFromText('Requires 3+ years of experience in retail.')).toBe('3+');
    expect(experienceYearsFromText("3-5 years' relevant experience")).toBe('3-5');
    expect(experienceYearsFromText('mindestens 2 Jahre Berufserfahrung')).toBe('2+');
    expect(experienceYearsFromText("2 à 5 ans d'expérience")).toBe('2-5');
    expect(experienceYearsFromText('Founded 25 years ago.')).toBeNull();
  });
});

describe('normalizeJobMetaTags', () => {
  it('cleans, dedupes and orders tags', () => {
    expect(normalizeJobMetaTags([
      'Visa Sponsorship', ['Skill', 'Python'], ['Org Size', '51-200'], ['skill', 'python'], ' visa sponsorship ', ['', 'x'], ['board', ''], 42,
      ['Seniority', 'senior'],
    ])).toEqual([['seniority', 'senior'], ['org_size', '51-200'], ['skill', 'Python'], 'Visa Sponsorship', '42']);
  });

  it('caps tags at 100, keeping shared keys first', () => {
    const tags = [...Array.from({ length: 150 }, (_, index) => `board tag ${index}`), ['seniority', 'senior']];
    const normalized = normalizeJobMetaTags(tags);
    expect(normalized).toHaveLength(MAX_JOB_META_TAGS);
    expect(normalized[0]).toEqual(['seniority', 'senior']);
  });

  it('trims long text', () => {
    const [tag] = normalizeJobMetaTags([['department', 'x'.repeat(500)]]);
    expect((tag as [string, string])[1]).toHaveLength(80);
  });
});

describe('enrichScrapedJob', () => {
  afterEach(() => {
    delete process.env.JOB_META_TAGS_ENABLED;
  });

  it('adds title seniority and experience unless the source gave them', () => {
    expect(enrichScrapedJob(job({ name: 'Senior Nurse', description: '2+ years of experience' })).meta)
      .toEqual([['seniority', 'senior'], ['seniority_from', 'title'], ['experience_years', '2+'], ['experience_years_from', 'description']]);
    expect(enrichScrapedJob(job({ name: 'Senior Nurse', meta: [['seniority', 'lead']] })).meta).toEqual([['seniority', 'lead']]);
    expect(enrichScrapedJob(job({ name: 'Nurse' })).meta).toBeUndefined();
  });

  it('writes nothing new when switched off', () => {
    process.env.JOB_META_TAGS_ENABLED = 'false';
    expect(enrichScrapedJob(job({ name: 'Senior Nurse', meta: ['x'] })).meta).toBeUndefined();
  });

  it('writes no salary fields', () => {
    const enriched = enrichScrapedJob(job({ name: 'Senior Nurse', description: 'Pay: $40 per hour' }));
    expect(enriched.salary_min).toBeUndefined();
    expect(enriched.salary_source).toBeUndefined();
  });

  it('is idempotent', () => {
    const once = enrichScrapedJob(job({ name: 'Senior Nurse', description: '3+ years of experience' }));
    expect(enrichScrapedJob(structuredClone(once))).toEqual(once);
  });
});

describe('switches on stored jobs', () => {
  afterEach(() => {
    delete process.env.JOB_META_TAGS_ENABLED;
  });

  it('hides stored tags when switched off', () => {
    process.env.JOB_META_TAGS_ENABLED = '0';
    expect(applyJobEnrichmentSwitches(job({ meta: ['x'] })).meta).toBeUndefined();
  });

  it('fills in jobs saved before enrichment existed', () => {
    expect(applyJobEnrichmentSwitches(job({ name: 'Store Manager' }))).toMatchObject({ meta: [['seniority', 'manager'], ['seniority_from', 'title']] });
  });

  it('strips only what enrichment added', () => {
    const stored = job({ meta: ['x'] });
    expect(stripJobEnrichment(stored, { meta: true })).toBe(true);
    expect(stripJobEnrichment(stored, { meta: true })).toBe(false);
  });
});

describe('reenrichScrapedJob', () => {
  it('recomputes worked-out tags but keeps what the source gave', () => {
    const stored = job({
      name: 'Store Manager',
      meta: [['seniority', 'senior'], ['seniority_from', 'title'], ['department', 'Retail']],
    });
    expect(reenrichScrapedJob(stored)).toMatchObject({
      meta: [['seniority', 'manager'], ['seniority_from', 'title'], ['department', 'Retail']],
    });
    const given = job({ meta: [['seniority', 'lead']] });
    expect(reenrichScrapedJob(given)).toMatchObject({ meta: [['seniority', 'lead']] });
  });

  it('leaves the stored tags alone when told not to touch them', () => {
    const stored = job({ name: 'Store Manager', meta: [['department', 'Retail']] });
    expect(reenrichScrapedJob(stored, { meta: false }).meta).toEqual([['department', 'Retail']]);
  });
});
