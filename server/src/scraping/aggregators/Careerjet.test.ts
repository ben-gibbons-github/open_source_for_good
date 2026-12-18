import { describe, expect, it } from 'vitest';
import { buildScrapedJobKey } from '../core/JobKey.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { careerjetJobId, careerjetKeywordQueries, careerjetLocations, careerjetPlace, mapCareerjetJob, US_STATES } from './CareerjetAPI.js';
import { CAREERJET_REGIONS, DEFAULT_CAREERJET_LOCALES } from './CareerjetMarkets.js';

const posting = {
  title: 'Registered Nurse (RN) - Med Surg', company: 'Medical Solutions', locations: 'Austin, TX', date: 'Sun, 27 Sep 2026 07:59:54 GMT',
  description: 'Seeking a travel <b>nurse</b> RN...', url: 'https://jobviewtrack.com/v2/abc', salary_min: '1835', salary_max: '1835', salary_type: 'W',
  salary_currency_code: 'USD', site: '',
};

describe('Careerjet', () => {
  it('maps a posting with a stable id, pay and its language', () => {
    const job = mapCareerjetJob('en_US', posting);
    expect(job).toMatchObject({
      title: 'Registered Nurse (RN) - Med Surg', company: 'Medical Solutions', location: 'Austin, TX, United States',
      sourceUrl: 'https://jobviewtrack.com/v2/abc', description: 'Seeking a travel nurse RN...', tags: ['Careerjet', 'US', 'en'],
      salaryMin: 1835, salaryMax: 1835, salaryCurrency: 'USD', salaryPeriod: 'week', salarySource: 'posted',
    });
    // The tracking link differs per query; the id doesn't.
    expect(mapCareerjetJob('en_US', { ...posting, url: 'https://jobviewtrack.com/v2/xyz' })?.sourceJobId).toBe(job?.sourceJobId);
    expect(careerjetJobId('en_GB', posting)).not.toBe(job?.sourceJobId);
    expect(mapCareerjetJob('en_US', { ...posting, company: '' })?.company).toBe('Employer not named');
  });

  it('maps other markets and what a contract filter says', () => {
    const job = mapCareerjetJob('fr_FR', { ...posting, title: 'Aide-soignant H/F', locations: 'Haguenau, Bas-Rhin', salary_type: '' }, {
      locale: 'fr_FR', location: 'Bas-Rhin', keyword: '', contractperiod: 'p',
    });
    expect(job).toMatchObject({ location: 'Haguenau, Bas-Rhin, France', type: 'Part-time', tags: ['Careerjet', 'FR', 'fr'], meta: [['employment_type', 'part-time']] });
    expect(mapCareerjetJob('ja_JP', { ...posting, locations: '東京都練馬区' })?.location).toBe('東京都練馬区, Japan');
  });

  it('learns places from postings', () => {
    expect(careerjetPlace('en_US', posting)).toBe('Austin, TX');
    expect(careerjetPlace('es_AR', { ...posting, locations: 'Argentina' })).toBeNull();
  });

  it('asks each market as a whole, by region, then by its most-named places', () => {
    const locations = careerjetLocations(['nl_NL', 'es_PE'], { es_PE: { Lima: 50, Arequipa: 9, Cusco: 3 }, nl_NL: { Utrecht: 40, Amsterdam: 30 } });
    expect(locations.filter((entry) => entry.locale === 'nl_NL').map((entry) => entry.location))
      .toEqual(['', ...CAREERJET_REGIONS.nl_NL, 'Amsterdam']);
    expect(locations.filter((entry) => entry.locale === 'es_PE').map((entry) => entry.location)).toEqual(['', 'Lima', 'Arequipa', 'Cusco']);
    // Interleaved: one place from each market in turn.
    expect(locations.slice(0, 4)).toEqual([
      { locale: 'nl_NL', location: '' }, { locale: 'es_PE', location: '' }, { locale: 'nl_NL', location: 'Drenthe' }, { locale: 'es_PE', location: 'Lima' },
    ]);
  });

  it('pairs job titles with regions in English markets only', () => {
    const queries = careerjetKeywordQueries(['en_US', 'fr_FR', 'en_GB'], ['nurse', 'driver']);
    expect(queries).toHaveLength(2 * (US_STATES.length + 1));
    expect(queries[0]).toEqual({ locale: 'en_US', location: 'Alabama', keyword: 'nurse' });
    expect(queries.at(-1)).toEqual({ locale: 'en_GB', location: '', keyword: 'driver' });
  });

  it('leaves Russia out unless asked', () => {
    expect(DEFAULT_CAREERJET_LOCALES).not.toContain('ru_RU');
    expect(DEFAULT_CAREERJET_LOCALES).toContain('ja_JP');
  });
});

describe('job keys', () => {
  const base = { source: 'Careerjet', source_url: 'https://jobviewtrack.com/v2/abc', name: 'Nurse', company_name: 'Acme', location: 'Austin', posted: '2026-09-27' } as ScrapedJob;
  it('use the source job id when a source gives one', () => {
    expect(buildScrapedJobKey({ ...base, source_job_id: 'ABC123' })).toBe('id:careerjet:abc123');
    expect(buildScrapedJobKey(base)).toBe('url:https://jobviewtrack.com/v2/abc');
  });
});

describe('Careerjet in the search index', () => {
  it('reads each posting in its market language', async () => {
    const { buildIndexedJobDocument, prepareIndexedJob } = await import('../../searchIndex/jobDocument.js');
    const indexed = (locale: string, title: string, description: string) => {
      const job = mapCareerjetJob(locale, { ...posting, title, description, locations: 'Lyon' })!;
      const scraped = { name: job.title, company_name: job.company, location: job.location, remote: 'Unknown', location_lat: 0, location_lon: 0, description: job.description ?? '', type: 'Full-time', source: 'Careerjet', source_url: job.sourceUrl, source_job_id: job.sourceJobId, posted: '2026-09-27', impact_number: 0, audit_number: 0, audit_text: '', tags: job.tags ?? [] } as ScrapedJob;
      return buildIndexedJobDocument('Careerjet', prepareIndexedJob('Careerjet', scraped), buildScrapedJobKey(scraped), null, 1);
    };
    expect(indexed('fr_FR', 'Aide-soignant de nuit', 'Vous assurez les soins des patients dans le service').language).toBe('french');
    expect(indexed('en_GB', 'Night care assistant', 'You will support the patients on the ward').language).toBe('english');
  });
});
