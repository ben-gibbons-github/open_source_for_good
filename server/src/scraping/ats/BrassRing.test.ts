import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { brassRingLocation, fetchAllBrassRingJobs, mapBrassRingJob, parseBrassRingSettings, parseBrassRingSiteLine } from './BrassRingAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const settingsJson = JSON.stringify({ ClientNameForWindowTitle: 'Harbor Freight Tools', JobFieldsToDisplay: { Position1: 'autoreq', JobTitle: 'jobtitle', Position3: ['formtext10', 'formtext11', 'formtext1'], Summary: 'formtext16' } })
  .replace(/"/g, '&quot;');
const homePage = `<html><title>Search Jobs at | Harbor Freight Tools</title><input type="hidden" value="${settingsJson}" />
  <input name="__RequestVerificationToken" type="hidden" value="tok123" /><input type="hidden" id="CookieValue" value="enc456" /></html>`;
const job = (reqId: string, title: string, city: string) => ({
  Link: `https://sjobs.brassring.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=26281&siteid=6657&PageType=JobDetails&jobid=${reqId}`,
  Questions: [
    { QuestionName: 'reqid', Value: reqId }, { QuestionName: 'jobtitle', Value: title }, { QuestionName: 'lastupdated', Value: '09/25/2026' },
    { QuestionName: 'latitude', Value: '40.8156' }, { QuestionName: 'longitude', Value: '-81.4331' },
    { QuestionName: 'formtext10', Value: '2901 Whipple Ave NW' }, { QuestionName: 'formtext11', Value: city }, { QuestionName: 'formtext1', Value: 'OH' },
    { QuestionName: 'formtext16', Value: 'Help customers &amp; stock shelves.' },
  ],
});
const site = { partnerId: '26281', siteId: '6657', name: 'Harbor Freight Tools', host: 'sjobs.brassring.com' };

describe('BrassRing', () => {
  it('reads site lines', () => {
    expect(parseBrassRingSiteLine('26281|6657|Harbor Freight Tools')).toEqual(site);
    expect(parseBrassRingSiteLine('26203|5302|SingHealth|xjobs.brassring.com')).toMatchObject({ host: 'xjobs.brassring.com' });
    expect(parseBrassRingSiteLine('26281|6657')).toBeNull();
  });

  it('reads the card fields from the site settings', () => {
    expect(parseBrassRingSettings(homePage)).toEqual({
      company: 'Harbor Freight Tools', locationFields: ['formtext10', 'formtext11', 'formtext1'], locationSearchFields: [], summaryField: 'formtext16',
    });
  });

  // Field layouts seen on real sites: [card location fields, location-search fields, values] -> place.
  it.each([
    ['Harbor Freight', ['formtext10', 'formtext11', 'formtext1'], ['formtext1'], { formtext10: '26677 Agoura Road', formtext11: 'Calabasas', formtext1: 'CA' }, 'Calabasas, CA'],
    ['Walgreens', ['autoreq', 'formtext22', 'formtext21'], [], { autoreq: '1872082BR', formtext21: '104 WILMOT RD,DEERFIELD,IL 60015 ' }, 'Deerfield, IL'],
    ['Walgreens zip', ['formtext22'], [], { formtext22: '519 S MAIN ST,STILLWATER,OK,74074' }, 'Stillwater, OK'],
    ['Home Depot', ['location'], ['location'], { location: '3507 - SW ALBUQUERQUE ' }, 'SW Albuquerque'],
    ['Best Buy', ['formtext12', 'formtext10', 'formtext1'], ['location'], { formtext12: 'ISLANDIA', formtext10: 'New York ', formtext1: 'Part time ' }, 'Islandia, New York'],
    ['BAE', ['formtext20', 'formtext31', 'formtext30'], [], { formtext20: 'Endicott', formtext31: 'New York ', formtext30: 'United States ' }, 'Endicott, New York, United States'],
    ['PFG', ['formtext6', 'formtext5', 'location'], ['formtext5'], { formtext6: 'Core-Mark ', formtext5: 'Aurora, Colorado (CO) ', location: 'CM Denver, CO (2588) ' }, 'Aurora, Colorado'],
    ['ADM', ['formtext8', 'formtext9', 'department'], [], { formtext8: 'Decatur      ', formtext9: 'IL - Illinois ', department: 'Operations: Manufacturing, Production, Maintenance' }, 'Decatur, IL'],
    ['ADM Germany', ['formtext10', 'formtext9'], [], { formtext10: 'Germany', formtext9: 'Berlin' }, 'Berlin, Germany'],
    ['General Atomics', ['department', 'formtext5', 'formtext4'], ['formtext4', 'formtext5'], { department: 'General Atomics Aeronautical Systems', formtext5: 'Poway', formtext4: 'California ' }, 'Poway, California'],
    ['AAFES', ['formtext3', 'formtext2'], ['formtext3'], { formtext3: 'United States - Arizona - Davis-Monthan AFB', formtext2: 'Intermittent' }, 'Davis-Monthan AFB, Arizona, United States'],
    ['AAFES abroad', ['formtext3'], ['formtext3'], { formtext3: 'Kuwait - - Arifjan ' }, 'Arifjan, Kuwait'],
    ['Deltek', ['formtext1'], ['location', 'formtext1'], { formtext1: 'India-Bangalore' }, 'Bangalore, India'],
    ['HCL', ['formtext4', 'formtext1', 'location'], ['location', 'formtext4'], { formtext4: 'Noida ', location: 'INDIA ' }, 'Noida, India'],
    ['Westat', ['autoreq'], ['location'], { location: 'MD - Bethesda ' }, 'Bethesda, MD'],
    ['TeamHealth', ['formtext25', 'formtext23'], ['location'], { formtext25: 'Nurse Practitioner ', formtext23: 'Post-Acute Care ', formtext32: 'Primary Care Advanced Practice Clinician in Murphy, NC' }, 'Murphy, NC'],
    ['Fairfax', ['location'], [], { location: 'Various ' }, ''],
    ['Home Depot with state', ['location'], ['location'], { location: '0654 - COMMERCE,CA ' }, 'Commerce, CA'],
    ['US Steel', ['formtext13', 'formtext6'], ['location', 'formtext13'], { formtext13: 'Gary ', formtext6: 'US-Exempt' }, 'Gary'],
  ])('finds the place on %s', (_site, locationFields, locationSearchFields, values, place) => {
    expect(brassRingLocation(new Map(Object.entries(values)), { locationFields, locationSearchFields })).toBe(place);
  });

  it('names the country for postings that only have US coordinates', () => {
    const settings = parseBrassRingSettings(homePage);
    const bare = { ...job('9', 'Store Manager', ''), Questions: job('9', 'Store Manager', '').Questions.filter((question) => !String(question.QuestionName).startsWith('formtext')) };
    expect(mapBrassRingJob(site, settings, bare)).toMatchObject({ location: 'United States', lat: 40.8156, lon: -81.4331 });
  });

  it('maps a posting', () => {
    expect(mapBrassRingJob(site, parseBrassRingSettings(homePage), job('1433686', 'Retail Stocking Manager', 'Canton, OH, United States'))).toMatchObject({
      title: 'Retail Stocking Manager', company: 'Harbor Freight Tools', location: 'Canton, OH, United States', lat: 40.8156, lon: -81.4331,
      posted: '2026-09-25T00:00:00.000Z', description: 'Help customers & stock shelves.',
      sourceUrl: 'https://sjobs.brassring.com/TGnewUI/Search/home/HomeWithPreLoad?partnerid=26281&siteid=6657&PageType=JobDetails&jobid=1433686',
    });
  });

  it('keeps one copy of postings an employer lists on several sites', async () => {
    const partner = `8${runId.slice(-5).replace(/\D/g, '2')}`;
    process.env.BRASSRING_SITES = `${partner}|100|Acme,${partner}|200|Acme`;
    process.env.BRASSRING_PAGE_DELAY_MS = '0';
    process.env.BRASSRING_CONCURRENCY = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      if (!init?.method || init.method === 'GET') return new Response(homePage, { status: 200 });
      const body = JSON.parse(String(init.body));
      // Site 200's first page repeats site 100's postings; its second page has one of its own.
      const jobs = body.siteId === '100'
        ? (body.pageNumber === 1 ? [job('1', 'Cashier', 'Akron, OH, United States'), job('2', 'Stocker', 'Kent, OH, United States')] : [])
        : (body.pageNumber === 1 ? [job('1', 'Cashier', 'Akron, OH, United States'), job('2', 'Stocker', 'Kent, OH, United States')] : body.pageNumber === 2 ? [job('3', 'Driver', 'Canton, OH, United States')] : []);
      return new Response(JSON.stringify({ Jobs: { Job: jobs }, JobsCount: body.siteId === '100' ? 2 : 3 }), { status: 200 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `BrassRingTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllBrassRingJobs());
    expect(jobs.map((scraped) => scraped.name).sort()).toEqual(['Cashier', 'Driver', 'Stocker']);
  });

  it('opens a session and pages through the search with its cookies and token', async () => {
    process.env.BRASSRING_SITES = `9${runId.slice(-5).replace(/\D/g, '1')}|6657|Harbor Freight Tools`;
    process.env.BRASSRING_PAGE_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const posts: Array<{ page: number; cookie: string | null; token: string | null; session: string }> = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (!init?.method || init.method === 'GET') {
        return new Response(homePage, { status: 200, headers: [['Set-Cookie', 'tg_session=abc; path=/'], ['Set-Cookie', 'tg_rft=def; path=/; HttpOnly']] });
      }
      const body = JSON.parse(String(init.body));
      const headers = new Headers(init.headers);
      posts.push({ page: body.pageNumber, cookie: headers.get('cookie'), token: headers.get('rft'), session: body.encryptedSessionValue });
      const jobs = body.pageNumber === 1 ? [job('1', 'Cashier', 'Akron, OH, United States'), job('2', 'Stocker', 'Kent, OH, United States')]
        : body.pageNumber === 2 ? [job('3', 'Manager', 'Canton, OH, United States')] : [];
      return new Response(JSON.stringify({ Jobs: { Job: jobs }, JobsCount: 3 }), { status: 200 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `BrassRingTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllBrassRingJobs());
    expect(jobs.map((scraped) => scraped.name).sort()).toEqual(['Cashier', 'Manager', 'Stocker']);
    expect(posts).toEqual([
      { page: 1, cookie: 'tg_session=abc; tg_rft=def', token: 'tok123', session: 'enc456' },
      { page: 2, cookie: 'tg_session=abc; tg_rft=def', token: 'tok123', session: 'enc456' },
    ]);
  });
});
