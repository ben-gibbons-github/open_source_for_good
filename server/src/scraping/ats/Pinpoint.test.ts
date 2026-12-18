import { describe, expect, it } from 'vitest';
import { mapPinpointPosting, parsePinpointSiteLine } from './PinpointAPI.js';

const site = { slug: 'dofe', name: 'The Duke of Edinburgh’s Award' };
const posting = {
  id: '573209',
  title: 'Operations Officer  Bristol  ',
  url: 'https://dofe.pinpointhq.com/en/postings/fe83ea85-4331-4321-b143-3dac4fe51334',
  description: '<div>Supporting young people.</div>',
  benefits: '<div>Generous pension.</div>',
  compensation_minimum: 30247,
  compensation_maximum: 35585,
  compensation_currency: 'GBP',
  compensation_frequency: 'year',
  compensation_visible: true,
  deadline_at: '2026-10-11T23:59:59+01:00',
  employment_type_text: 'Fixed Term - Full Time',
  workplace_type: 'remote',
  location: { city: 'Bristol ', name: 'Bristol', province: 'United Kingdom ' },
  job: { department: { name: 'Operations England' } },
};

describe('Pinpoint', () => {
  it('reads board lines, skipping the app host', () => {
    expect(parsePinpointSiteLine('dofe|The Duke of Edinburgh’s Award')).toEqual(site);
    expect(parsePinpointSiteLine('app')).toBeNull();
  });

  it('maps a posting with its pay, place and closing date', () => {
    const job = mapPinpointPosting(site, posting, Date.parse('2026-09-28'))!;
    expect(job).toMatchObject({
      title: 'Operations Officer Bristol',
      company: 'The Duke of Edinburgh’s Award',
      location: 'Bristol, United Kingdom',
      remote: 'Remote',
      type: 'Full-time',
      sourceUrl: posting.url,
      salaryMin: 30247,
      salaryMax: 35585,
      salaryCurrency: 'GBP',
    });
    expect(job.description).toContain('Generous pension');
    // Past its closing date, a posting is left out.
    expect(mapPinpointPosting(site, posting, Date.parse('2026-10-20'))).toBeNull();
  });
});
