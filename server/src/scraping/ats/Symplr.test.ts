import { describe, expect, it } from 'vitest';
import { mapSymplrJob, parseSymplrSiteLine } from './SymplrAPI.js';

const site = { client: 'lifecarecareers', name: 'Life Care Centers of America' };
const job = (overrides: Record<string, unknown> = {}) => ({
  id: 'TOnMzt7wbE6-rcKzAufWEw', title: 'LPN Licensed Practical Nurse', summary: ': Come and grow with us!', isInternalOnly: false,
  organization: 'Life Care Center of Reno', city: 'Reno', state: 'NV', lastOpening: '2026-08-24T21:39:57.455108Z', validThrough: null,
  compensationMin: 28, compensationMax: 34, googleSalaryUnit: 'HOUR', googleEmploymentType: null,
  publicFieldValues: [{ name: 'Shift', value: 'Nights', standardName: null }, { name: 'Employment Status', value: 'Part-Time', standardName: 'Status' }],
  ...overrides,
});

describe('symplr', () => {
  it('reads site lines', () => {
    expect(parseSymplrSiteLine('LifeCareCareers|Life Care Centers of America')).toEqual(site);
    expect(parseSymplrSiteLine('lifecarecareers')).toBeNull();
  });

  it('files postings under the client, with the facility as a tag', () => {
    expect(mapSymplrJob(site, job())).toMatchObject({
      title: 'LPN Licensed Practical Nurse', company: 'Life Care Centers of America', location: 'Reno, NV, US', type: 'Part-time',
      sourceUrl: 'https://lifecarecareers.hcshiring.com/jobs/TOnMzt7wbE6-rcKzAufWEw', description: 'Come and grow with us!',
      salaryMin: 28, salaryMax: 34, salaryPeriod: 'hour', salarySource: 'posted',
      meta: [['facility', 'Life Care Center of Reno'], ['shift', 'Nights']],
    });
  });

  it('skips internal-only and expired postings', () => {
    expect(mapSymplrJob(site, job({ isInternalOnly: true }))).toBeNull();
    expect(mapSymplrJob(site, job({ validThrough: '2020-01-01T00:00:00Z' }))).toBeNull();
    expect(mapSymplrJob(site, job({ compensationMin: null, compensationMax: null }))?.salaryMin).toBeUndefined();
  });
});
