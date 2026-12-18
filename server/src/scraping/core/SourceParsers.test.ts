import { describe, expect, it } from 'vitest';

import { prettifyCompanySlug } from './PortalIngestionUtils.js';
import { takeRotatingSlice } from './ScrapeCursorStore.js';
import { parseWorkdayBoardLine, parseWorkdayPostedOn } from '../ats/WorkdayAPI.js';
import { parseHiringPostHeader } from '../aggregators/HackerNewsWhoIsHiringAPI.js';
import { mapArbeitsagenturJob } from '../aggregators/ArbeitsagenturAPI.js';
import { parseWeWorkRemotelyRss } from '../weworkremotely/WeWorkRemotelyRss.js';

const DAY_MS = 24 * 60 * 60 * 1000;
const NOW = Date.parse('2026-09-26T12:00:00Z');

describe('prettifyCompanySlug', () => {
  it('title-cases slugs and keeps common acronyms upper-case', () => {
    expect(prettifyCompanySlug('palona-ai')).toBe('Palona AI');
    expect(prettifyCompanySlug('acme_labs')).toBe('Acme Labs');
  });
});

describe('takeRotatingSlice', () => {
  it('wraps around the end of the list', () => {
    expect(takeRotatingSlice(['a', 'b', 'c', 'd'], 3, 3)).toEqual(['d', 'a', 'b']);
    expect(takeRotatingSlice(['a', 'b'], 0, 10)).toEqual(['a', 'b']);
  });
});

describe('Workday parsing', () => {
  it('turns relative posted text into dates', () => {
    expect(parseWorkdayPostedOn('Posted Today', NOW)).toBe(new Date(NOW).toISOString());
    expect(parseWorkdayPostedOn('Posted Yesterday', NOW)).toBe(new Date(NOW - DAY_MS).toISOString());
    expect(parseWorkdayPostedOn('Posted 3 Days Ago', NOW)).toBe(new Date(NOW - 3 * DAY_MS).toISOString());
    expect(parseWorkdayPostedOn('Posted 30+ Days Ago', NOW)).toBe(new Date(NOW - 31 * DAY_MS).toISOString());
    expect(parseWorkdayPostedOn('', NOW)).toBeUndefined();
  });

  it('parses validated board lines', () => {
    expect(parseWorkdayBoardLine('adobe|wd5|external_experienced|Adobe')).toEqual({
      tenant: 'adobe', wdN: 'wd5', site: 'external_experienced', name: 'Adobe',
    });
    expect(parseWorkdayBoardLine('adobe|external')).toBeNull();
  });
});

describe('parseHiringPostHeader', () => {
  it('pulls company, role, location, and salary out of the pipe-separated header', () => {
    const parsed = parseHiringPostHeader(
      'Quill | Fullstack SWE | Full-time | Remote, PT&#x2F;ET hours preferred | $150 - 210K USD + equity | <a href="https:&#x2F;&#x2F;quill.co&#x2F;">https:&#x2F;&#x2F;quill.co&#x2F;</a><p>I’m a co-founder...',
    );
    expect(parsed).toMatchObject({
      company: 'Quill',
      title: 'Fullstack SWE',
      type: 'Full-time',
      location: 'Remote, PT/ET hours preferred',
      salary: '$150 - 210K USD + equity',
      remote: true,
    });
  });

  it('skips free-form posts without a header', () => {
    expect(parseHiringPostHeader('We are hiring lots of people, email me!')).toBeNull();
  });
});

describe('mapArbeitsagenturJob', () => {
  it('maps a listing to a job with a public detail URL and coordinates', () => {
    const job = mapArbeitsagenturJob({
      stellenangebotsTitel: 'Qualitätsbeauftragter (m/w/d)',
      hauptberuf: 'Qualitätsmanager/in',
      firma: 'Pflege GmbH',
      referenznummer: '10001-1003768078-S',
      stellenlokationen: [{ adresse: { ort: 'Hamburg', region: 'HAMBURG' }, breite: 53.54, laenge: 10.03 }],
      datumErsteVeroeffentlichung: '2026-09-26',
      arbeitszeitVollzeit: true,
      festgehalt: 16,
      verguetungsangabe: 'STUNDENLOHN',
    });
    expect(job).toMatchObject({
      title: 'Qualitätsbeauftragter (m/w/d)',
      company: 'Pflege GmbH',
      location: 'Hamburg, Germany',
      type: 'Full-time',
      sourceUrl: 'https://www.arbeitsagentur.de/jobsuche/jobdetail/10001-1003768078-S',
      salaryPeriod: 'hour',
      lat: 53.54,
      lon: 10.03,
    });
  });
});

describe('parseWeWorkRemotelyRss', () => {
  it('splits "Company: Role" titles and keeps the posting link', () => {
    const xml = `<rss><channel><item>
      <title>Squarespace: Senior Staff Operations Manager</title>
      <region>Anywhere in the World</region>
      <country></country>
      <category>Management and Finance</category>
      <type>Full-Time</type>
      <description>&lt;p&gt;We are looking for an operator.&lt;/p&gt;</description>
      <pubDate>Fri, 25 Sep 2026 07:31:05 +0000</pubDate>
      <link>https://weworkremotely.com/remote-jobs/squarespace-senior-staff-operations-manager</link>
    </item></channel></rss>`;
    expect(parseWeWorkRemotelyRss(xml, 'Management and Finance')).toEqual([expect.objectContaining({
      title: 'Senior Staff Operations Manager',
      company: 'Squarespace',
      location: 'Anywhere in the World',
      type: 'Full-Time',
      sourceUrl: 'https://weworkremotely.com/remote-jobs/squarespace-senior-staff-operations-manager',
      posted: '2026-09-25T07:31:05.000Z',
      description: 'We are looking for an operator.',
    })]);
  });
});
