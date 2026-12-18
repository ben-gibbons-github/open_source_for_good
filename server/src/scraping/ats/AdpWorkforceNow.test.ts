import { describe, expect, it } from 'vitest';
import { adpClientName, mapAdpRequisition, parseAdpCareerCenterLine } from './AdpWorkforceNowAPI.js';

const center = { cid: 'a4c08bd3-eedf-419a-9fb6-5d2ac8a3bafa' };

describe('ADP Workforce Now', () => {
  it('reads career center lines', () => {
    expect(parseAdpCareerCenterLine('A4C08BD3-EEDF-419A-9FB6-5D2AC8A3BAFA')).toEqual(center);
    expect(parseAdpCareerCenterLine('a4c08bd3-eedf-419a-9fb6-5d2ac8a3bafa|Postle')).toEqual({ ...center, name: 'Postle' });
    expect(parseAdpCareerCenterLine('# comment')).toBeNull();
  });

  it('reads the employer name from client settings', () => {
    const features = (name: string) => ({ meta: { customFieldGroup: { stringFields: [{ nameCode: { codeValue: 'ClientID' }, stringValue: 'tlknp' }, { nameCode: { codeValue: 'ClientName' }, stringValue: name }] } } });
    expect(adpClientName(features('Postle Operating LLC'))).toBe('Postle Operating LLC');
    expect(adpClientName(features('LADD MEMORIAL HOSPITAL'))).toBe('Ladd Memorial Hospital');
    expect(adpClientName(features('RIVERPOINT MEDICAL LLC'))).toBe('Riverpoint Medical LLC');
    expect(adpClientName({})).toBe('');
  });

  it('maps a requisition with pay', () => {
    const job = mapAdpRequisition(center, 'Postle Operating LLC', {
      itemID: '9202037049483_1', requisitionTitle: '2nd Shift Welders', postDate: '2026-09-24T10:13:00.000-04:00',
      payGradeRange: { minimumRate: { amountValue: 17, currencyCode: 'USD' }, maximumRate: { amountValue: 26, currencyCode: 'USD' } },
      workLevelCode: { shortName: 'Full Time' },
      customFieldGroup: { codeFields: [{ codeValue: 'HR', shortName: 'Hourly', nameCode: { codeValue: 'SalaryType' } }], stringFields: [{ stringValue: '641760', nameCode: { codeValue: 'ExternalJobID' } }] },
      requisitionLocations: [{ nameCode: { shortName: ' Elkhart, IN, US' } }],
    });
    expect(job).toMatchObject({
      title: '2nd Shift Welders', company: 'Postle Operating LLC', location: 'Elkhart, IN, US', type: 'Full-time',
      salaryMin: 17, salaryMax: 26, salaryPeriod: 'hour', salarySource: 'posted',
      sourceUrl: 'https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid=a4c08bd3-eedf-419a-9fb6-5d2ac8a3bafa&ccId=19000101_000001&jobId=641760&lang=en_US',
    });
  });

  it('falls back to "Employer not named" without a name', () => {
    expect(mapAdpRequisition(center, '', { itemID: '1', requisitionTitle: 'Cook' })?.company).toBe('Employer not named');
  });
});
