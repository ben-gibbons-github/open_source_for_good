import { describe, expect, it } from 'vitest';
import { seniorityFromLabel, seniorityPairs } from './JobMetaTags.js';
import { readLabeledJobFields } from './LabeledJobFields.js';
import { postedSalary, postedSalaryFromText } from './PortalIngestionUtils.js';
import { inferSalaryPeriod, salaryFromRange } from './SalaryText.js';
import { schemaOrgMeta, schemaOrgSalary } from './SchemaOrgJobPosting.js';
import { mapEuresJob } from '../aggregators/EuresAPI.js';
import { mapArbeitsagenturJob } from '../aggregators/ArbeitsagenturAPI.js';
import { mapTeachingVacancy } from '../aggregators/UkPublicSectorAPI.js';
import { mapMcfJob } from '../aggregators/MyCareersFutureAPI.js';

describe('salary helpers', () => {
  it('checks structured ranges and infers the period', () => {
    expect(salaryFromRange('120000', '150000', 'usd')).toEqual({ min: 120000, max: 150000, currency: 'USD', period: 'year' });
    expect(salaryFromRange(5750, 7500, 'SGD')).toEqual({ min: 5750, max: 7500, currency: 'SGD', period: 'month' });
    expect(salaryFromRange(22, 18, 'USD')).toEqual({ min: 18, max: 22, currency: 'USD', period: 'hour' });
    expect(salaryFromRange(650, null, 'GBP', ['year', 'day', 'hour'])).toEqual({ min: 650, max: 650, currency: 'GBP', period: 'day' });
    expect(salaryFromRange(0, 0, 'USD')).toBeNull();
    expect(salaryFromRange(5, 5, 'USD', 'year')).toBeNull();
    expect(inferSalaryPeriod(3, 4, 'USD')).toBeNull();
  });

  it('marks source pay as posted or estimated', () => {
    expect(postedSalaryFromText('$87k - $121k')).toEqual({ salaryMin: 87000, salaryMax: 121000, salaryCurrency: 'USD', salaryPeriod: 'year', salarySource: 'posted' });
    expect(postedSalaryFromText('Competitive')).toEqual({});
    expect(postedSalary({ min: 50000, max: 60000, currency: 'GBP', period: 'year' }, 'estimated'))
      .toMatchObject({ salarySource: 'estimated', salaryIsEstimated: true });
  });
});

describe('seniority labels', () => {
  it.each([
    ['Mid-Senior Level', 'mid'], ['entry_level', 'entry'], ['Director', 'director'], ['Internship', 'intern'],
    ['Senior', 'senior'], ['Executive', 'executive'], ['Manager/Supervisor', 'manager'], ['Not Applicable', null],
  ])('%s -> %s', (label, level) => {
    expect(seniorityFromLabel(label)).toBe(level);
  });

  it('keeps the source label beside the level', () => {
    expect(seniorityPairs('Entry-level')).toEqual([['seniority', 'entry'], ['experience_level', 'Entry-level']]);
  });
});

describe('readLabeledJobFields', () => {
  it('reads iCIMS-style fields and pay', () => {
    const { meta, salary } = readLabeledJobFields([
      { label: 'Job ID', value: '2026-11569' },
      { label: 'Job Locations', value: 'US-TX-Houston' },
      { label: 'Position Type', value: 'Regular Full-Time' },
      { label: 'Category', value: 'Nursing' },
      { label: 'Career Level', value: 'Experienced' },
      { label: 'Remote', value: 'Yes' },
      { label: 'Min', value: 'USD $19.00/Hr.' },
      { label: 'Max', value: 'USD $23.00/Hr.' },
      { label: 'Recruiter Phone', value: '555-1234' },
      { label: 'Facility', value: 'Main Campus' },
    ]);
    expect(salary).toEqual({ min: 19, max: 23, currency: 'USD', period: 'hour' });
    expect(meta).toEqual([
      ['employment_type', 'Regular Full-Time'], ['category', 'Nursing'], ['seniority', 'senior'], ['experience_level', 'Experienced'],
      ['workplace_type', 'remote'], ['facility', 'Main Campus'],
    ]);
  });

  it('reads a combined range', () => {
    expect(readLabeledJobFields([{ label: 'Combined Salary Range', value: 'USD $142,696.00 - USD $158,303.00 /Yr.' }]).salary)
      .toEqual({ min: 142696, max: 158303, currency: 'USD', period: 'year' });
  });
});

describe('schema.org JobPosting', () => {
  it('reads numeric and text pay', () => {
    expect(schemaOrgSalary({ currency: 'NZD', value: { value: '26.86', unitText: 'HOUR' } })).toEqual({ min: 26.86, max: 26.86, currency: 'NZD', period: 'hour' });
    expect(schemaOrgSalary({ currency: 'USD', value: { minValue: 50000, maxValue: 60000, unitText: 'YEAR' } })).toEqual({ min: 50000, max: 60000, currency: 'USD', period: 'year' });
    expect(schemaOrgSalary({ currency: 'GBP', value: { value: '£32,597-£35,412', unitText: 'YEAR' } })).toEqual({ min: 32597, max: 35412, currency: 'GBP', period: 'year' });
    expect(schemaOrgSalary({ currency: 'GBP', value: { value: 'Competitive', unitText: 'YEAR' } })).toBeNull();
  });

  it('reads the descriptive fields', () => {
    expect(schemaOrgMeta({
      employmentType: ['FULL_TIME', 'TEMPORARY'], industry: 'Education', occupationalCategory: 'teacher',
      experienceRequirements: { monthsOfExperience: 36 }, skills: 'Python, SQL', jobLocationType: 'TELECOMMUTE',
    })).toEqual([
      ['employment_type', 'full-time'], ['employment_type', 'temporary'], ['industry', 'Education'], ['category', 'teacher'],
      ['experience_years', '3+'], ['skill', 'Python'], ['skill', 'SQL'], ['workplace_type', 'remote'],
    ]);
  });
});

describe('source mappers', () => {
  it('tags EURES ads', () => {
    const job = mapEuresJob({
      id: 'X1', title: 'Aide-soignant', positionScheduleCodes: ['parttime'], positionOfferingCode: 'temporarytohire', numberOfPosts: 3,
      euresFlag: true, employer: { name: 'Clinique', organisationSizeCode: null, sectorCodes: [] }, locationMap: { FR: [] },
      jobCategoriesCodes: ['http://data.europa.eu/esco/occupation/a1b2c3d4-0000-4000-8000-000000000000', 'http://data.europa.eu/esco/skill/s1'],
    });
    expect(job?.meta).toEqual([
      ['employment_type', 'part-time'], ['contract_type', 'temporary to permanent'], ['esco_occupation', 'a1b2c3d4-0000-4000-8000-000000000000'],
      ['openings', '3'], 'open to EU applicants',
    ]);
  });

  it('tags Arbeitsagentur ads', () => {
    const job = mapArbeitsagenturJob({
      referenznummer: 'R1', stellenangebotsTitel: 'Lagerist', firma: 'Acme', arbeitszeitVollzeit: true, vertragsdauer: 'UNBEFRISTET',
      stellenangebotsart: 'ARBEIT', hauptberuf: 'Fachlagerist/in', quereinstiegGeeignet: true, festgehalt: 2800,
    });
    expect(job).toMatchObject({ salaryMin: 2800, salaryPeriod: 'month' });
    expect(job?.meta).toEqual([
      ['employment_type', 'full-time'], ['contract_type', 'permanent'], ['category', 'job'], ['occupation', 'Fachlagerist/in'], 'open to career changers',
    ]);
  });

  it('reads Teaching Vacancies pay', () => {
    const job = mapTeachingVacancy({
      title: 'Teacher of Science', url: 'https://teaching-vacancies.service.gov.uk/jobs/x', hiringOrganization: { name: 'Academy' },
      employmentType: ['FULL_TIME'], occupationalCategory: 'teacher',
      baseSalary: { currency: 'GBP', value: { value: '£32,597-£35,412', unitText: 'YEAR' } },
    });
    expect(job).toMatchObject({ salaryMin: 32597, salaryMax: 35412, salaryCurrency: 'GBP', salaryPeriod: 'year', salarySource: 'posted' });
    expect(job?.meta).toEqual([['sector', 'education'], ['employment_type', 'full-time'], ['category', 'teacher']]);
  });

  it('maps MyCareersFuture levels', () => {
    const job = mapMcfJob({
      uuid: 'u1', title: 'Accounts Executive', postedCompany: { name: 'ACME PTE. LTD.', ssicDescription2020: 'ACCOUNTING SERVICES', employeeCount: 20 },
      positionLevels: [{ position: 'Executive' }], minimumYearsExperience: 2, employmentTypes: [{ employmentType: 'Full Time' }],
    });
    expect(job?.meta).toEqual([
      ['seniority', 'mid'], ['experience_level', 'Executive'], ['experience_years', '2+'], ['employment_type', 'Full Time'],
      ['industry', 'Accounting services'], ['org_size', '20'],
    ]);
  });
});
