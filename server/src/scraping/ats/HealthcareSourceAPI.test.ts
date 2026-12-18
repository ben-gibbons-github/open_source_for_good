import { describe, expect, it } from 'vitest';
import { mapHealthcareSourceJob, parseHealthcareSourceSiteLine } from './HealthcareSourceAPI.js';

const site = { client: 'crouse', name: 'Crouse Health' };
const hit = (source: Record<string, unknown>) => ({ _id: 'x', _source: {
  title: 'Nursing Assistant-Neurosciences', datePosted: '2026-08-10T00:00:00Z', documentId: '503_19088', employmentType: 'Part-Time-24hrs/week',
  occupationalCategory: 'Clinical', hiringOrganization: { name: 'Crouse Hospital', subOrganization: { name: 'Crouse Hospital' } },
  jobLocation: { address: { addressLocality: 'Syracuse', addressRegion: 'NY' }, geoLocation: { lat: 43.04, lon: -76.14 } },
  userArea: { active: true, isInternalOnly: false, shift: 'Evenings', salaryRange: '' }, ...source } });

describe('HealthcareSource Position Manager', () => {
  it('maps a public posting to its job page on the site', () => {
    const job = mapHealthcareSourceJob(site, hit({}))!;
    expect([job.title, job.company, job.location, job.type, job.sourceUrl]).toEqual(
      ['Nursing Assistant-Neurosciences', 'Crouse Health', 'Syracuse, NY, US', 'Part-time', 'https://pm.healthcaresource.com/CS/crouse#/job/19088']);
    expect([job.lat, job.lon]).toEqual([43.04, -76.14]);
  });

  it('skips internal-only and inactive postings', () => {
    expect(mapHealthcareSourceJob(site, hit({ userArea: { isInternalOnly: true } }))).toBeNull();
    expect(mapHealthcareSourceJob(site, hit({ userArea: { active: false } }))).toBeNull();
  });

  it('reads client|name lines', () => {
    expect(parseHealthcareSourceSiteLine('Crouse|Crouse Health')).toEqual(site);
    expect(parseHealthcareSourceSiteLine('crouse')).toBeNull();
  });
});
