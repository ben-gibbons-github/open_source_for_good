import { describe, expect, it } from 'vitest';
import { mapCornerstoneRequisition, parseCornerstoneContext, parseCornerstoneDate, parseCornerstoneSiteLine } from './CornerstoneAPI.js';

const site = { tenant: 'ouc', siteId: '6', name: 'Orlando Utilities Commission' };

describe('Cornerstone', () => {
  it('reads site lines and the page context', () => {
    expect(parseCornerstoneSiteLine('OUC|6|Orlando Utilities Commission')).toEqual(site);
    expect(parseCornerstoneSiteLine('henkel|1')).toEqual({ tenant: 'henkel', siteId: '1', name: 'Henkel' });
    expect(parseCornerstoneSiteLine('henkel')).toBeNull();
    const html = `<script type="text/javascript">if(!csod.context || !csod.context.token) csod.context={"corp":"ouc","cultureID":1,"cultureName":"en-US","endpoints":{"cloud":"https://us.api.csod.com/","api":"/"},"token":"abc.def"};</script>`;
    expect(parseCornerstoneContext(html)).toMatchObject({ token: 'abc.def', cultureName: 'en-US', endpoints: { cloud: 'https://us.api.csod.com/' } });
    expect(parseCornerstoneContext('<html></html>')).toBeNull();
  });

  it('reads dates in the site culture', () => {
    expect(parseCornerstoneDate('09/28/2026', 'en-US')).toBe('2026-09-28T00:00:00.000Z');
    expect(parseCornerstoneDate('28/09/2026', 'en-GB')).toBe('2026-09-28T00:00:00.000Z');
    expect(parseCornerstoneDate('-', 'en-GB')).toBeUndefined();
  });

  it('maps a requisition', () => {
    expect(mapCornerstoneRequisition(site, 'en-US', {
      requisitionId: 2589, displayJobTitle: 'Water System Operator (SH)', postingEffectiveDate: '09/28/2026',
      externalDescription: 'Monitors and operates the water system.', locations: [{ city: 'Orlando', state: 'FL', country: 'US' }, { city: 'Orlando', state: 'FL', country: 'US' }],
    })).toMatchObject({
      title: 'Water System Operator (SH)', company: 'Orlando Utilities Commission', location: 'Orlando, FL, US', type: 'Full-time',
      sourceUrl: 'https://ouc.csod.com/ux/ats/careersite/6/home/requisition/2589?c=ouc', posted: '2026-09-28T00:00:00.000Z',
    });
  });
});
