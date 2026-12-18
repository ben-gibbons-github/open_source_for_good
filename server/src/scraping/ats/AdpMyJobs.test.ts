import { describe, expect, it } from 'vitest';
import { adpMyJobsEmployer, mapAdpMyJobsRequisition, parseAdpMyJobsSiteLine } from './AdpMyJobsAPI.js';

describe('ADP MyJobs', () => {
  it('reads site lines', () => {
    expect(parseAdpMyJobsSiteLine('PepBoysCareers')).toEqual({ site: 'pepboyscareers' });
    expect(parseAdpMyJobsSiteLine('murphyusa|Murphy USA')).toEqual({ site: 'murphyusa', name: 'Murphy USA' });
    expect(parseAdpMyJobsSiteLine('# comment')).toBeNull();
  });

  it('names the employer from the site brand, else the legal name', () => {
    expect(adpMyJobsEmployer({ name: 'Pep Boys External', clientName: 'THE PEP BOYS - MANNY MOE & JACK LLC' })).toBe('Pep Boys');
    expect(adpMyJobsEmployer({ name: 'Careers', clientName: 'MURPHY OIL USA INC' })).toBe('Murphy Oil USA Inc');
  });

  it('maps a requisition with its detail page', () => {
    const job = mapAdpMyJobsRequisition('murphyusa', 'Murphy USA', {
      reqId: '5001228147106', jobTitle: 'Cashier - Ferguson', careerSiteDomains: ['murphyusa'],
      requisitionLocations: [
        { address: { cityName: 'Tupelo', countrySubdivisionLevel1: { codeValue: 'MS' }, country: { codeValue: 'USA' } }, primaryIndicator: false },
        { address: { cityName: 'Starkville', countrySubdivisionLevel1: { codeValue: 'MS' }, country: { codeValue: 'USA' }, geoCoordinate: { latitude: 33.43, longitude: -88.84 } }, primaryIndicator: true },
      ],
    }, { jobDescription: '<p>Ring up sales</p>', category: 'Sales & Operations', salaried: 'Hourly', postingDate: '2026-09-28T01:39:40Z' });
    expect(job).toMatchObject({
      title: 'Cashier - Ferguson', company: 'Murphy USA', location: 'Starkville, MS, US; Tupelo, MS, US',
      lat: 33.43, lon: -88.84, posted: '2026-09-28T01:39:40.000Z', description: '<p>Ring up sales</p>',
      meta: [['category', 'Sales & Operations'], ['pay_basis', 'Hourly']],
      sourceUrl: 'https://myjobs.adp.com/murphyusa/cx/job-details?reqId=5001228147106',
    });
  });

  it('keeps a requisition without its detail page', () => {
    const job = mapAdpMyJobsRequisition('gnc', 'GNC', { reqId: '1', jobTitle: 'Sales Associate PT' });
    expect(job).toMatchObject({ description: '', type: 'Part-time', location: 'United States', meta: [] });
    expect(mapAdpMyJobsRequisition('gnc', 'GNC', { reqId: '2' })).toBeNull();
  });
});
