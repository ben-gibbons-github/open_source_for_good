import { afterEach, describe, expect, it } from 'vitest';
import { applyJobEnrichmentSwitches, enrichScrapedJob, reenrichScrapedJob, stripJobEnrichment } from './JobEnrichment.js';
import { experienceYearsFromText, MAX_JOB_META_TAGS, normalizeJobMetaTags, seniorityFromTitle } from './JobMetaTags.js';
import { parseAmount, parseSalaryFromText } from './SalaryText.js';
import type { ScrapedJob } from './ScrapedJob.js';

function job(overrides: Partial<ScrapedJob> = {}): ScrapedJob {
  return {
    name: 'Nurse', company_name: 'Acme', location: 'Denver, CO', remote: 'No', location_lat: 0, location_lon: 0,
    description: '', type: 'Full-time', source: 'Test', source_url: 'https://example.com/1', posted: '2026-09-01',
    impact_number: 0, audit_number: 0, audit_text: '', tags: [], ...overrides,
  };
}

describe('parseAmount', () => {
  it('reads thousands and decimal separators', () => {
    expect(parseAmount('120,000')).toBe(120000);
    expect(parseAmount('45.000')).toBe(45000);
    expect(parseAmount('45.000,50')).toBe(45000.5);
    expect(parseAmount('1,234.56')).toBe(1234.56);
    expect(parseAmount('18.50')).toBe(18.5);
    expect(parseAmount('18,50')).toBe(18.5);
    expect(parseAmount('45 000')).toBe(45000);
  });
});

describe('parseSalaryFromText', () => {
  it('reads US pay transparency ranges', () => {
    expect(parseSalaryFromText('The base salary range for this role is $120,000 - $150,000 per year.'))
      .toEqual({ min: 120000, max: 150000, currency: 'USD', period: 'year' });
    expect(parseSalaryFromText('Pay range: $120K–$150K')).toEqual({ min: 120000, max: 150000, currency: 'USD', period: 'year' });
    expect(parseSalaryFromText('Compensation: $120-150k')).toEqual({ min: 120000, max: 150000, currency: 'USD', period: 'year' });
    expect(parseSalaryFromText('<p>Salary Range: <b>$85,000</b> to <b>$95,000</b></p>')).toEqual({ min: 85000, max: 95000, currency: 'USD', period: 'year' });
  });

  it('reads hourly pay', () => {
    expect(parseSalaryFromText('Pay: $18.50 - $22.00/hr')).toEqual({ min: 18.5, max: 22, currency: 'USD', period: 'hour' });
    expect(parseSalaryFromText('We offer $25 per hour plus benefits.')).toEqual({ min: 25, max: 25, currency: 'USD', period: 'hour' });
    expect(parseSalaryFromText('Starting wage $17.25')).toEqual({ min: 17.25, max: 17.25, currency: 'USD', period: 'hour' });
  });

  it('reads European formats and currencies', () => {
    expect(parseSalaryFromText('Gehalt: 45.000 - 55.000 € brutto pro Jahr')).toEqual({ min: 45000, max: 55000, currency: 'EUR', period: 'year' });
    expect(parseSalaryFromText('Salaire : de 30 000 à 35 000 € par an')).toEqual({ min: 30000, max: 35000, currency: 'EUR', period: 'year' });
    expect(parseSalaryFromText('Salary £25,000 - £30,000 pa')).toEqual({ min: 25000, max: 30000, currency: 'GBP', period: 'year' });
    expect(parseSalaryFromText('£25k-£30k salary')).toEqual({ min: 25000, max: 30000, currency: 'GBP', period: 'year' });
    expect(parseSalaryFromText('Vergütung 3.500 € monatlich')).toEqual({ min: 3500, max: 3500, currency: 'EUR', period: 'month' });
    expect(parseSalaryFromText('Stundenlohn 14,50 € pro Stunde')).toEqual({ min: 14.5, max: 14.5, currency: 'EUR', period: 'hour' });
  });

  it('reads kronor', () => {
    expect(parseSalaryFromText('Lön: 32 000 kr per månad', { location: 'Uppsala, Sweden' })).toEqual({ min: 32000, max: 32000, currency: 'SEK', period: 'month' });
    expect(parseSalaryFromText('Lønn: 550 000 - 650 000 kr per år', { location: 'Oslo, Norway' })).toEqual({ min: 550000, max: 650000, currency: 'NOK', period: 'year' });
  });

  it('uses the local dollar', () => {
    expect(parseSalaryFromText('Salary: $70,000 - $80,000', { location: 'Toronto, ON' })?.currency).toBe('CAD');
    expect(parseSalaryFromText('Salary: $90,000 - $100,000', { location: 'Sydney NSW, Australia' })?.currency).toBe('AUD');
    expect(parseSalaryFromText('Salary: CA$70,000 - CA$80,000', { location: 'Remote' })?.currency).toBe('CAD');
  });

  it('merges pay zones that stay close', () => {
    expect(parseSalaryFromText('Salary range: Zone A $140,000 - $190,000; Zone B $150,000 - $200,000.'))
      .toEqual({ min: 140000, max: 200000, currency: 'USD', period: 'year' });
  });

  it('ignores money that is not pay', () => {
    expect(parseSalaryFromText('We raised $50M in Series B funding and our revenue is $120 million.')).toBeNull();
    expect(parseSalaryFromText('A $5,000 sign-on bonus is available.')).toBeNull();
    expect(parseSalaryFromText('Sign-on bonus of $10,000 for nurses.')).toBeNull();
    expect(parseSalaryFromText('We match your 401(k) up to 6%, and offer $5,250 tuition reimbursement per year.')).toBeNull();
    expect(parseSalaryFromText('Manage a $2,000,000 budget across three sites.')).toBeNull();
    expect(parseSalaryFromText('Enjoy a $50 gift card on your first day.')).toBeNull();
    expect(parseSalaryFromText('Our customers save $120,000 a year.')).toBeNull();
    expect(parseSalaryFromText('Ages 18-65 welcome. Call 555-1234.')).toBeNull();
  });

  it('rejects implausible figures', () => {
    expect(parseSalaryFromText('Salary: $3 per hour')).toBeNull();
    expect(parseSalaryFromText('Salary: $900,000 per hour')).toBeNull();
    expect(parseSalaryFromText('Salary range: $10,000 - $900,000')).toBeNull();
  });

  it('keeps a salary followed by a bonus mention', () => {
    expect(parseSalaryFromText('Base salary $100,000 - $120,000 plus annual bonus.')).toEqual({ min: 100000, max: 120000, currency: 'USD', period: 'year' });
  });
});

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
    delete process.env.JOB_SALARY_ENRICHMENT_ENABLED;
    delete process.env.JOB_META_TAGS_ENABLED;
  });

  it('prefers the source salary and marks it posted', () => {
    const enriched = enrichScrapedJob(job({ salary_min: 150000, salary_max: 120000, description: 'Salary $10 - $12 per hour' }));
    expect(enriched).toMatchObject({ salary_min: 120000, salary_max: 150000, salary_source: 'posted' });
  });

  it('marks source estimates', () => {
    expect(enrichScrapedJob(job({ salary_min: 50000, salary_max: 60000, salary_is_estimated: true })).salary_source).toBe('estimated');
  });

  it('parses pay from the description when the source has none', () => {
    const enriched = enrichScrapedJob(job({ description: 'Pay range: $38 - $52 per hour.' }));
    expect(enriched).toMatchObject({ salary_min: 38, salary_max: 52, salary_currency: 'USD', salary_period: 'hour', salary_source: 'description' });
  });

  it('adds title seniority and experience unless the source gave them', () => {
    expect(enrichScrapedJob(job({ name: 'Senior Nurse', description: '2+ years of experience' })).meta)
      .toEqual([['seniority', 'senior'], ['seniority_from', 'title'], ['experience_years', '2+'], ['experience_years_from', 'description']]);
    expect(enrichScrapedJob(job({ name: 'Senior Nurse', meta: [['seniority', 'lead']] })).meta).toEqual([['seniority', 'lead']]);
    expect(enrichScrapedJob(job({ name: 'Nurse' })).meta).toBeUndefined();
  });

  it('writes nothing new when switched off', () => {
    process.env.JOB_SALARY_ENRICHMENT_ENABLED = 'false';
    process.env.JOB_META_TAGS_ENABLED = 'false';
    const enriched = enrichScrapedJob(job({ name: 'Senior Nurse', description: 'Pay: $40 per hour', meta: ['x'], salary_min: 1, salary_max: 2 }));
    expect(enriched.meta).toBeUndefined();
    expect(enriched.salary_source).toBeUndefined();
    expect(enriched.salary_min).toBe(1);
  });

  it('is idempotent', () => {
    const once = enrichScrapedJob(job({ name: 'Senior Nurse', description: 'Pay: $40 per hour' }));
    const twice = enrichScrapedJob(structuredClone(once));
    expect(twice).toEqual(once);
  });
});

describe('switches on stored jobs', () => {
  afterEach(() => {
    delete process.env.JOB_SALARY_ENRICHMENT_ENABLED;
    delete process.env.JOB_META_TAGS_ENABLED;
  });

  it('hides stored enrichment when switched off, keeping source salaries', () => {
    process.env.JOB_SALARY_ENRICHMENT_ENABLED = 'false';
    process.env.JOB_META_TAGS_ENABLED = '0';
    const parsed = applyJobEnrichmentSwitches(job({ salary_min: 40, salary_max: 40, salary_source: 'description', meta: ['x'] }));
    expect(parsed.salary_min).toBeUndefined();
    expect(parsed.meta).toBeUndefined();
    const posted = applyJobEnrichmentSwitches(job({ salary_min: 40, salary_max: 50, salary_source: 'posted' }));
    expect(posted).toMatchObject({ salary_min: 40, salary_max: 50 });
    expect(posted.salary_source).toBeUndefined();
  });

  it('fills in jobs saved before enrichment existed', () => {
    const served = applyJobEnrichmentSwitches(job({ name: 'Store Manager', description: 'Salary: $55,000 - $65,000' }));
    expect(served).toMatchObject({ salary_min: 55000, salary_max: 65000, salary_source: 'description', meta: [['seniority', 'manager'], ['seniority_from', 'title']] });
  });

  it('strips only what enrichment added', () => {
    const stored = job({ salary_min: 10, salary_max: 20, salary_source: 'posted', meta: ['x'] });
    expect(stripJobEnrichment(stored, { salary: true, meta: true })).toBe(true);
    expect(stored).toMatchObject({ salary_min: 10, salary_max: 20 });
    expect(stripJobEnrichment(stored, { salary: true, meta: true })).toBe(false);
  });
});

describe('parseSalaryFromText edge cases from real postings', () => {
  it('keeps on-target earnings out of the base range', () => {
    expect(parseSalaryFromText('Pay Range $180,025 — $242,890 USD OTE (On Target Earning) $405,056 — $485,780 USD'))
      .toEqual({ min: 180025, max: 242890, currency: 'USD', period: 'year' });
  });

  it('reads "entre ... et ..." ranges', () => {
    expect(parseSalaryFromText('Rémunération entre 38 000 et 42 000 € brut par an ; un variable pouvant atteindre 18 000 € brut par an'))
      .toEqual({ min: 38000, max: 42000, currency: 'EUR', period: 'year' });
  });

  it('reads a currency code after the first figure', () => {
    expect(parseSalaryFromText('The annual base salary is between $234,000 CAD and $351,000 CAD.', { location: 'Remote' }))
      .toEqual({ min: 234000, max: 351000, currency: 'CAD', period: 'year' });
  });

  it('does not merge separate single figures', () => {
    expect(parseSalaryFromText('Unlimited earning potential with $15/hour base pay; top earners make $30/hour.'))
      .toEqual({ min: 15, max: 15, currency: 'USD', period: 'hour' });
  });
});

describe('reenrichScrapedJob', () => {
  it('recomputes worked-out pay and tags but keeps what the source gave', () => {
    const stored = job({
      name: 'Store Manager', description: 'Salary: $55,000 - $65,000',
      salary_min: 1, salary_max: 2, salary_currency: 'USD', salary_period: 'year', salary_source: 'description',
      meta: [['seniority', 'senior'], ['seniority_from', 'title'], ['department', 'Retail']],
    });
    expect(reenrichScrapedJob(stored)).toMatchObject({
      salary_min: 55000, salary_max: 65000, salary_source: 'description',
      meta: [['seniority', 'manager'], ['seniority_from', 'title'], ['department', 'Retail']],
    });
    const posted = job({ salary_min: 10, salary_max: 20, salary_source: 'posted', meta: [['seniority', 'lead']] });
    expect(reenrichScrapedJob(posted)).toMatchObject({ salary_min: 10, salary_max: 20, meta: [['seniority', 'lead']] });
  });

  it('touches only the parts asked for: a salary-only backfill keeps the stored tags (2026-10-06)', () => {
    const stored = () => job({ name: 'Store Manager', description: 'Salary: $55,000 - $65,000', meta: [['department', 'Retail']] });
    expect(reenrichScrapedJob(stored(), { salary: true, meta: false }))
      .toMatchObject({ salary_min: 55000, salary_max: 65000, meta: [['department', 'Retail']] });
    const tagsOnly = reenrichScrapedJob(stored(), { salary: false, meta: true });
    expect(tagsOnly.salary_min).toBeUndefined();
    expect(tagsOnly.meta).toContainEqual(['seniority', 'manager']);
  });
});

describe("a source's own pay, checked for plausibility (2026-10-06 veracity audit)", () => {
  it('reads a yearly amount labelled weekly, monthly or hourly as yearly', () => {
    expect(enrichScrapedJob(job({ salary_min: 33500, salary_max: 55000, salary_currency: 'USD', salary_period: 'week' })))
      .toMatchObject({ salary_min: 33500, salary_max: 55000, salary_period: 'year', salary_source: 'posted' });
    expect(enrichScrapedJob(job({ salary_min: 241200, salary_max: 298800, salary_currency: 'USD', salary_period: 'month' })))
      .toMatchObject({ salary_period: 'year' });
    expect(enrichScrapedJob(job({ salary_min: 69990, salary_currency: 'USD', salary_period: 'hour' }))).toMatchObject({ salary_period: 'year' });
  });

  it('keeps only the bottom of a range whose top has a digit too many', () => {
    const reed = enrichScrapedJob(job({ salary_min: 35000, salary_max: 450000, salary_currency: 'GBP', salary_period: 'year' }));
    expect(reed).toMatchObject({ salary_min: 35000, salary_period: 'year' });
    expect(reed.salary_max).toBeUndefined();
    const hourly = enrichScrapedJob(job({ salary_min: 25, salary_max: 2500, salary_currency: 'USD', salary_period: 'hour' }));
    expect(hourly).toMatchObject({ salary_min: 25, salary_period: 'hour' });
    expect(hourly.salary_max).toBeUndefined();
  });

  it('drops pay no period fits, and reads the description instead', () => {
    const dropped = enrichScrapedJob(job({ salary_min: 5_000_000, salary_currency: 'USD', salary_period: 'year' }));
    expect(dropped.salary_min).toBeUndefined();
    expect(dropped.salary_source).toBeUndefined();
    expect(enrichScrapedJob(job({ salary_min: 2_000_000, salary_currency: 'USD', salary_period: 'week', description: 'Pay: $30 per hour.' })))
      .toMatchObject({ salary_min: 30, salary_period: 'hour', salary_source: 'description' });
  });

  it('reads an amount that fits only an hour as an hourly rate, whatever period it was filed under', () => {
    expect(enrichScrapedJob(job({ salary_min: 22, salary_currency: 'USD', salary_period: 'year' }))).toMatchObject({ salary_min: 22, salary_period: 'hour' });
    expect(enrichScrapedJob(job({ salary_min: 14, salary_max: 16.5, salary_currency: 'USD', salary_period: 'week' }))).toMatchObject({ salary_period: 'hour' });
    // An amount that could be a day's pay too stays as filed.
    expect(enrichScrapedJob(job({ salary_min: 58, salary_max: 62, salary_currency: 'USD', salary_period: 'month' }))).toMatchObject({ salary_period: 'month' });
  });

  it('leaves plausible pay, low amounts and currencies or periods it can\'t judge as the source gave them', () => {
    expect(enrichScrapedJob(job({ salary_min: 22584, salary_max: 164301, salary_currency: 'USD', salary_period: 'year' })))
      .toMatchObject({ salary_min: 22584, salary_max: 164301, salary_period: 'year' });
    expect(enrichScrapedJob(job({ salary_min: 3000, salary_max: 5000, salary_currency: 'USD', salary_period: 'year' })))
      .toMatchObject({ salary_min: 3000, salary_max: 5000 });
    expect(enrichScrapedJob(job({ salary_min: 19300, salary_currency: 'HNL', salary_period: 'month' }))).toMatchObject({ salary_min: 19300, salary_period: 'month' });
    expect(enrichScrapedJob(job({ salary_min: 30000, salary_max: 35000, salary_currency: 'TWD' }))).toMatchObject({ salary_min: 30000, salary_max: 35000 });
  });
});
