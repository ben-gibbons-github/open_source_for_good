import { describe, expect, it } from 'vitest';
import { mapIdealistHit, parseIdealistSettings } from './IdealistAPI.js';

describe('Idealist', () => {
  it('reads the search settings from the jobs page', () => {
    const html = '..."algolia":{"mock":false,"appId":"NSV3AUESS7","analyticsApiKey":"eec","searchApiKey":"c2730ea10ab82787f2f3cc961e8c1e06","siteIndexName":"idealist7-production","orgIndexName":"idealist7-org"},...';
    expect(parseIdealistSettings(html)).toEqual({ appId: 'NSV3AUESS7', apiKey: 'c2730ea10ab82787f2f3cc961e8c1e06', indexName: 'idealist7-production' });
    expect(parseIdealistSettings('<html></html>')).toBeNull();
  });

  it('maps a job with pay, place and focus areas', () => {
    const job = mapIdealistHit({
      objectID: 'a567', type: 'JOB', name: 'Advocate Supervisor', description: 'ABOUT FAMILY LAW CASA', orgName: 'Family Law CASA of King County',
      orgType: 'NONPROFIT', city: 'Tukwila', state: 'WA', country: 'US', locationType: 'HYBRID', published: 1790612767,
      url: { en: '/en/nonprofit-job/a567-advocate-supervisor' }, jobType: ['FULL_TIME'], professionalLevel: 'PROFESSIONAL',
      areasOfFocus: ['CHILDREN_YOUTH', 'LEGAL_ASSISTANCE'], salaryMinimum: '74000.00', salaryMaximum: '76000.00', salaryPeriod: 'YEAR', salaryCurrency: 'USD',
      _geoloc: { lat: 47.458, lng: -122.2476 },
    });
    expect(job).toMatchObject({
      title: 'Advocate Supervisor', company: 'Family Law CASA of King County', location: 'Tukwila, WA, US', remote: 'Hybrid', type: 'Full-time',
      sourceUrl: 'https://www.idealist.org/en/nonprofit-job/a567-advocate-supervisor', salaryMin: 74000, salaryMax: 76000, salaryPeriod: 'year',
      lat: 47.458, lon: -122.2476, posted: new Date(1790612767 * 1000).toISOString(),
      meta: [['sector', 'nonprofit'], ['category', 'children youth'], ['category', 'legal assistance'], ['seniority_from', 'professional']],
    });
  });

  it('names remote postings and anonymous employers', () => {
    expect(mapIdealistHit({ name: 'Grant Writer', url: { en: '/en/job/x' }, locationType: 'REMOTE', remoteCountry: 'US', isPostedAnonymously: true, type: 'INTERNSHIP' }))
      .toMatchObject({ location: 'Remote (US)', remote: 'Remote', company: 'Employer not named', type: 'Internship' });
  });
});
