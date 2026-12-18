import { afterEach, describe, expect, it, vi } from 'vitest';

// The cursor file is real state (it schedules the weekly Arbeitsagentur crawl): keep tests off it.
vi.mock('../core/ScrapeCursorStore.js', () => ({
  readScrapeCursor: async () => 0,
  writeScrapeCursor: async () => undefined,
  takeRotatingSlice: <T>(items: T[]) => items,
}));

import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { fetchAllArbeitsagenturJobs } from './ArbeitsagenturAPI.js';
import { fetchAllEuresJobs } from './EuresAPI.js';
import { fetchAllEdJoinJobs, mapEdJoinPosting } from './EdJoinAPI.js';
import { fetchAllSchoolSpringJobs } from './SchoolSpringAPI.js';
import { fetchAllMyCareersFutureJobs } from './MyCareersFutureAPI.js';
import { parseHelloWorkCards, parseHelloWorkTotal } from './HelloWorkAPI.js';
import { parseTaiwanJobs } from './TaiwanJobsAPI.js';
import { fetchAllReedJobs } from './ReedAPI.js';
import { mapTeachingVacancy, parseNhsSearchPage } from './UkPublicSectorAPI.js';
import { fetchAllCalCareersJobs, parseCalCareersPosting } from './CalCareersAPI.js';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fetchAllWorkforceAustraliaJobs } from './WorkforceAustraliaAPI.js';
import { fetchAllJobBankJobs } from './JobBankAPI.js';
import { fetchAllJobRoomJobs } from './JobRoomAPI.js';
import { fetchAllPlatsbankenJobs } from './PlatsbankenAPI.js';
import { fetchAllWorkableSearchJobs } from '../ats/WorkableSearchAPI.js';
import { fetchAllHimalayasJobs } from '../miscScrapers/HimalayasAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };
const testSources = new Set<string>();

// Cached pages are tagged with this source name, so cleanup removes only this run's rows,
// never real cached pages for the same hosts.
function inComponent<T>(componentName: string, callback: () => Promise<T>): Promise<T> {
  const source = `${componentName}Test${runId}`;
  testSources.add(source);
  return runWithScrapeRunContext({ componentName: source, deadlineMs: Date.now() + 120_000, httpCacheTtlMs: null }, callback);
}

function json(body: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json', ...headers } });
}

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  for (const source of testSources) {
    deleteScraperHttpCacheRows({ source });
  }
});

describe('cache scopes', () => {
  it('caches a recurring URL once per scope period', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const fetchMock = vi.fn(async () => new Response('page', { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const url = `https://scope-test.example/${runId}/newest`;
    const day = 24 * 60 * 60 * 1000;

    await inComponent('Scope', () => scraperFetch(url, undefined, { cacheScope: cacheScopeForDays(1, 0) }));
    const sameDay = await inComponent('Scope', () => scraperFetch(url, undefined, { cacheScope: cacheScopeForDays(1, day / 2) }));
    const nextDay = await inComponent('Scope', () => scraperFetch(url, undefined, { cacheScope: cacheScopeForDays(1, day + 1) }));

    expect(sameDay.fromCache).toBe(true);
    expect(nextDay.fromCache).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});

describe('Arbeitsagentur full crawl', () => {
  it('splits queries over the 10,000-result cap by occupational field, then state, for each offer type', async () => {
    process.env.ARBEITSAGENTUR_MODE = 'full';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const job = (n: string) => ({ stellenangebotsTitel: `Pflegekraft ${n}`, firma: 'Pflege GmbH', referenznummer: n, stellenlokationen: [{ adresse: { ort: 'Berlin' } }] });
    const fetchMock = vi.fn(async (input: string) => {
      const url = new URL(input);
      if (url.searchParams.get('angebotsart') === '4') {
        return json({ maxErgebnisse: 1, ergebnisliste: [{ ...job(`azubi-${runId}`), stellenangebotsart: 'AUSBILDUNG' }] });
      }
      if (url.searchParams.get('angebotsart') !== '1') return json({ maxErgebnisse: 0, ergebnisliste: [] });
      if (!url.searchParams.has('berufsfeld')) {
        return json({ maxErgebnisse: 20_000, ergebnisliste: [], facetten: { berufsfeld: { counts: { Altenpflege: 12_000, Biologie: 2 } } } });
      }
      if (url.searchParams.get('berufsfeld') === 'Biologie') {
        return json({ maxErgebnisse: 2, ergebnisliste: [job(`bio-${runId}-1`), job(`bio-${runId}-2`)] });
      }
      if (!url.searchParams.has('wo')) return json({ maxErgebnisse: 12_000, ergebnisliste: [] });
      return url.searchParams.get('wo') === 'Berlin'
        ? json({ maxErgebnisse: 1, ergebnisliste: [job(`berlin-${runId}`)] })
        : json({ maxErgebnisse: 0, ergebnisliste: [] });
    });
    vi.stubGlobal('fetch', fetchMock);

    const jobs = await inComponent('Arbeitsagentur', () => fetchAllArbeitsagenturJobs());

    expect(jobs.map((scraped) => scraped.source_url).sort()).toEqual([
      expect.stringContaining(`azubi-${runId}`),
      expect.stringContaining(`berlin-${runId}`),
      expect.stringContaining(`bio-${runId}-1`),
      expect.stringContaining(`bio-${runId}-2`),
    ].sort());
    const berlinQuery = fetchMock.mock.calls.map(([input]) => new URL(input as string)).find((url) => url.searchParams.get('wo') === 'Berlin');
    expect(berlinQuery?.searchParams.get('berufsfeld')).toBe('Altenpflege');
    expect(jobs.find((scraped) => scraped.source_url.includes(`azubi-${runId}`))?.type).toBe('Apprenticeship');
  });
});

describe('EURES', () => {
  const euresJob = (id: string, overrides: Record<string, unknown> = {}) => ({
    id, title: `Job ${id}`, description: '<p>Poste</p><br>à pourvoir', creationDate: Date.UTC(2026, 8, 20),
    locationMap: { FR: ['FRK28'] }, positionScheduleCodes: ['fulltime'], positionOfferingCode: 'directhire',
    employer: { name: 'Relais Vacances' }, ...overrides,
  });
  const location = (entries: Array<[string, number, Array<[string, number]>?]>) => ({
    POSITION_LOCATION: { facetEntriesList: entries.map(([code, count, children = []]) => ({ code, count, childrenList: children.map(([c, n]) => ({ code: c, count: n, childrenList: [] })) })) },
  });

  it('maps jobs, names regions and files placeholder or job-centre employers as not named', async () => {
    process.env.EURES_SESSION_ID = `test-map-${runId}`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      if (body.locationCodes.length === 0) return json({ numberRecords: 3, jvs: [], facets: location([['fr', 3], ['de', 9], ['NS', 1]]) });
      return json({ numberRecords: 3, jvs: [
        euresJob(`a${runId}`, { positionScheduleCodes: ['parttime'] }),
        euresJob(`b${runId}`, { employer: { name: 'siehe Beschreibung' } }),
        euresJob(`c${runId}`, { employer: { name: 'Oficina de Treball del SOC' } }),
      ], facets: {} });
    }));

    const jobs = await inComponent('Eures', () => fetchAllEuresJobs());
    expect(jobs.map((job) => job.company_name)).toEqual(['Relais Vacances', 'Employer not named', 'Employer not named']);
    expect(jobs[0]).toMatchObject({ name: `Job a${runId}`, company_name: 'Relais Vacances', location: 'Haute-Savoie, France', type: 'Part-time', posted: '2026-09-20T00:00:00.000Z' });
    expect(jobs[0].description).toBe('Poste à pourvoir');
    expect(jobs[0].source_url).toBe(`https://europa.eu/eures/portal/jv-se/jv-details/a${runId}?lang=en`);
  });

  it('splits a country over the 10,000-result cap into regions, skipping countries with their own source', async () => {
    process.env.EURES_SESSION_ID = `test-split-${runId}`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const queried: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      const where = body.locationCodes[0] ?? 'all';
      queried.push(`${where}:${body.page}`);
      if (where === 'all') return json({ numberRecords: 12_050, jvs: [], facets: location([['be', 12_000, [['be1', 50], ['be2', 60]]], ['se', 50]]) });
      if (where === 'be') return json({ numberRecords: 12_000, jvs: [], facets: location([['be', 12_000, [['be1', 50], ['be2', 60]]]]) });
      const count = where === 'be1' ? 50 : 60;
      const onPage = body.page === 1 ? Math.min(50, count) : count - 50;
      return json({ numberRecords: count, jvs: Array.from({ length: onPage }, (_, i) => euresJob(`${where}-${body.page}-${i}-${runId}`, { locationMap: { BE: ['BE251'] } })), facets: {} });
    }));

    const jobs = await inComponent('Eures', () => fetchAllEuresJobs());
    expect(jobs).toHaveLength(110);
    expect(jobs[0].location).toBe('Arr. Brugge, Belgium');
    expect(queried.sort()).toEqual(['all:1', 'be1:1', 'be2:1', 'be2:2', 'be:1']);
  });

  it('retries pages EURES answers with a 400 or a cut-off body, without caching them', async () => {
    process.env.EURES_SESSION_ID = `test-retry-${runId}`;
    process.env.EURES_RETRY_DELAY_MS = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const answers: Array<() => Response> = [
      () => new Response('{"error":"bad"}', { status: 400, statusText: 'Bad Request' }),
      () => new Response('', { status: 200 }),
      () => new Response('{"numberRecords":1,"jvs":[{"title":"cut', { status: 200 }),
    ];
    let calls = 0;
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      if (body.locationCodes.length === 0) return json({ numberRecords: 1, jvs: [], facets: location([['fr', 1]]) });
      calls += 1;
      return answers.shift()?.() ?? json({ numberRecords: 1, jvs: [euresJob(`retry-${runId}`)], facets: {} });
    }));

    const jobs = await inComponent('Eures', () => fetchAllEuresJobs());
    expect(jobs.map((job) => job.name)).toEqual([`Job retry-${runId}`]);
    expect(calls).toBe(4);
    // Only the whole page was stored: a second run replays it.
    const again = await inComponent('Eures', () => fetchAllEuresJobs());
    expect(again).toHaveLength(1);
    expect(calls).toBe(4);
  });

  it('crawls the smallest countries first, keeping postings that name no employer', async () => {
    process.env.EURES_SESSION_ID = `test-unnamed-${runId}`;
    process.env.EURES_CONCURRENCY = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const queried: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (_input: string, init?: RequestInit) => {
      const body = JSON.parse(String(init?.body));
      const where = body.locationCodes[0] ?? 'all';
      queried.push(`${where}:${body.page}`);
      if (where === 'all') return json({ numberRecords: 90, jvs: [], facets: location([['nl', 60], ['fi', 30]]) });
      if (where === 'fi') {
        return json({ numberRecords: 30, jvs: Array.from({ length: 30 }, (_, i) => euresJob(`fi-${i}-${runId}`, { locationMap: { FI: ['FI1B1'] } })), facets: {} });
      }
      const onPage = body.page === 1 ? 50 : 10;
      return json({ numberRecords: 60, jvs: Array.from({ length: onPage }, (_, i) => euresJob(`nl-${body.page}-${i}-${runId}`, { employer: null })), facets: {} });
    }));

    const jobs = await inComponent('Eures', () => fetchAllEuresJobs());
    expect(jobs).toHaveLength(90);
    expect(jobs.filter((job) => job.company_name === 'Employer not named')).toHaveLength(60);
    expect(queried).toEqual(['all:1', 'fi:1', 'nl:1', 'nl:2']);
  });
});

describe('EdJoin', () => {
  it("reads EdJoin's own pay labels: Per Hour, and bi-weekly and semi-monthly amounts as a week's and a month's pay", () => {
    const posting = (dropdown: string, from = '18.34', to = '22.49') => mapEdJoinPosting({
      postingID: 1, positionTitle: 'Instructional Assistant', districtName: 'Fresno Unified', PayRangeFrom: from, PayRangeTo: to, PayRangeDropdown: dropdown,
    });
    expect(posting('Per Hour')).toMatchObject({ salaryMin: 18.34, salaryMax: 22.49, salaryPeriod: 'hour' });
    expect(posting('Annually', '60,000', '80,000')).toMatchObject({ salaryMin: 60000, salaryMax: 80000, salaryPeriod: 'year' });
    expect(posting('Bi-weekly', '2,000', '2,400')).toMatchObject({ salaryMin: 1000, salaryMax: 1200, salaryPeriod: 'week' });
    expect(posting('Semi-Monthly', '2,000', '2,400')).toMatchObject({ salaryMin: 4000, salaryMax: 4800, salaryPeriod: 'month' });
    expect(posting('Stipend', '3,821', '5,585')).toMatchObject({ salaryMin: 3821, salaryMax: 5585, salaryPeriod: undefined });
  });

  it('reads every listing page, then each posting page for its description', async () => {
    process.env.EDJOIN_LIST_URL = `https://edjoin-${runId}.example/Home/LoadJobs`;
    process.env.EDJOIN_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    // Posting pages are cached by URL: ids unique to this run never meet real cached pages.
    const firstId = 900_000_000 + (Date.now() % 90_000_000);
    const posting = (id: number, extra: Record<string, unknown> = {}) => ({
      postingID: id, positionTitle: 'Bus Driver', districtName: 'San Mateo-Foster City School District', city: 'San Mateo', stateName: 'California',
      postingDate: '/Date(1790294400000)/', FullTimePartTime: 'Part Time', jobType: 'Transportation', PayRangeFrom: '25.10', PayRangeTo: '31.40',
      PayRangeDropdown: 'Hourly', ...extra,
    });
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(String(input));
      if (url.host === `edjoin-${runId}.example`) {
        return url.searchParams.get('page') === '1'
          ? json({ totalPages: 2, totalRecords: 2, data: [posting(firstId)] })
          : json({ totalPages: 2, totalRecords: 2, data: [posting(firstId + 1, { positionTitle: 'Custodian', districtName: '' })] });
      }
      if (url.pathname.startsWith('/Home/JobPosting/')) {
        return new Response(`<html><script type="application/ld+json">{"@type":"JobPosting","description":"<p>Drive <b>routes</b></p>"}</script></html>`, { status: 200, headers: { 'Content-Type': 'text/html' } });
      }
      return new Response('not found', { status: 404 });
    }));

    const jobs = await inComponent('EdJoin', () => fetchAllEdJoinJobs());
    // The custodian posting names no employer.
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({
      name: 'Bus Driver', company_name: 'San Mateo-Foster City School District', location: 'San Mateo, California', type: 'Part-time',
      posted: '2026-09-25T00:00:00.000Z', description: 'Drive routes',
    });
    expect(jobs[0].source_url).toMatch(/^https:\/\/www\.edjoin\.org\/Home\/JobPosting\/\d+$/);
  });
});

describe('SchoolSpring', () => {
  it('pages the national listing, drops year-old postings and returns postings once their record names the district', async () => {
    process.env.SCHOOLSPRING_API_URL = `https://schoolspring-${runId}.example/api/Jobs`;
    process.env.SCHOOLSPRING_REQUEST_DELAY_MS = '0';
    process.env.SCHOOLSPRING_DETAIL_BUDGET = '2';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const recent = new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString().slice(0, 19);
    const listing = (id: number, extra: Record<string, unknown> = {}) => ({ jobId: id, employer: 'Unified School District', title: 'Bus Driver', location: 'Fresno, California', displayDate: recent, ...extra });
    const firstPage = [
      listing(1, { title: 'Paraprofessional', location: 'Multiple Locations' }),
      listing(2),
      listing(3, { title: '2019-2020 Grade 2 Teacher', displayDate: '2019-05-01T00:00:00' }),
      ...Array.from({ length: 997 }, (_, index) => listing(100 + index)),
    ];
    const detailRequests: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(String(input));
      if (url.pathname.endsWith('/GetPagedJobsWithSearch')) {
        return json({ success: true, value: { jobsList: url.searchParams.get('page') === '1' ? firstPage : [listing(5000, { title: 'Custodian' })] } });
      }
      detailRequests.push(url.pathname.split('/').pop() ?? '');
      return json({ success: true, value: {
        jobBoards: [{ jobBoardName: 'California Department of Education' }, { jobBoardName: 'Fresno Unified School District' }],
        jobInfo: { employerName: 'Fresno Unified', jobDescription: '<p>Support <b>students</b></p>', jobTypeName: 'Part-time', payMin: 18.5, payMax: 22, payTypeName: 'Hourly' },
        jobLocations: [{ displayLocation: 'Fresno, California', latitude: 36.74, longitude: -119.79 }, { displayLocation: 'Clovis, California', latitude: 36.83, longitude: -119.7 }],
      } });
    }));

    const jobs = await inComponent('SchoolSpring', () => fetchAllSchoolSpringJobs());
    // The budget covered two records; the other 998 listed postings wait for a later run.
    expect(detailRequests).toEqual(['1', '2']);
    expect(jobs).toHaveLength(2);
    expect(jobs[0]).toMatchObject({
      name: 'Paraprofessional', company_name: 'Fresno Unified School District', location: 'Fresno, California; Clovis, California',
      description: 'School/department: Unified School District. Support students', type: 'Part-time', salary_min: 18.5, salary_max: 22,
      salary_period: 'hour', location_lat: 36.74,
    });
    expect(jobs[0].source_url).toBe('https://www.schoolspring.com/?jobid=1');
  });
});

describe('CalCareers', () => {
  const page = (id: number, filing: string, extra = '') => `<html><body><h1>Job Posting</h1><div>Job Posting:</div><div>Office Technician</div>
    <div>Department of Motor Vehicles</div><div>JC-${id}</div><div>$3,500.00 - $4,400.00 per Month</div><div>Final Filing Date:</div><div>${filing}</div>
    <h2>Job Description and Duties</h2><p>Serve customers at the field office.</p><h2>Position Details</h2>
    <div>Working Title:</div><div>Office Technician (Typing)</div><div>Work Location:</div><div>San Mateo County</div>
    <div>Telework:</div><div>In Office</div><div>Job Type:</div><div>Permanent, Full Time</div>${extra}<script>var viewstate = "x";</script></body></html>`;

  it('parses a posting print page', () => {
    expect(parseCalCareersPosting(page(533000, '10/3/2026'), 533000)).toMatchObject({
      title: 'Office Technician (Typing)', company: 'Department of Motor Vehicles', location: 'San Mateo County, California', remote: 'Unknown',
      type: 'Full-time', salaryMin: 3500, salaryMax: 4400, salaryPeriod: 'month', filing: '2026-10-03',
    });
    expect(parseCalCareersPosting('<html>No job posting found</html>', 533001)).toBeNull();
  });

  it('reads new job control numbers each run, keeps open postings and drops closed ones', async () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'calcareers-test-'));
    process.env.CALCAREERS_STATE_FILE = path.join(dir, 'state.json');
    process.env.CALCAREERS_PRINT_URL = `https://calcareers-${runId}.example/JobPostingPrint.aspx?jcid=`;
    process.env.CALCAREERS_START_ID = '10000';
    process.env.CALCAREERS_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const published = new Map<number, string>([[4000, 'Until Filled'], [4001, '12/31/2099'], [4002, '1/2/2020'], [4004, '12/31/2099']]);
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const id = Number(new URL(String(input)).searchParams.get('jcid'));
      const filing = published.get(id);
      return new Response(filing ? page(id, filing) : '<html>not found</html>', { status: 200, headers: { 'Content-Type': 'text/html' } });
    }));

    try {
      const first = await inComponent('CalCareers', () => fetchAllCalCareersJobs());
      expect(first.map((job) => job.source_url.split('=').pop()).sort()).toEqual(['4000', '4001', '4004']);
      expect(first[0]).toMatchObject({ company_name: 'Department of Motor Vehicles', location: 'San Mateo County, California' });

      // A draft number below the newest gets published, and a new posting appears.
      published.set(4003, '12/31/2099');
      published.set(4010, '12/31/2099');
      const second = await inComponent('CalCareers', () => fetchAllCalCareersJobs());
      expect(second.map((job) => job.source_url.split('=').pop()).sort()).toEqual(['4000', '4001', '4003', '4004', '4010']);
      // Numbers are handed out in order: older ones are dated further back.
      const posted = (id: string) => Date.parse(String(second.find((job) => job.source_url.endsWith(`=${id}`))?.posted));
      expect(posted('4000')).toBeLessThan(posted('4010'));
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});

describe('MyCareersFuture', () => {
  it('reads every page and names the hiring employer, tidying names written in capitals', async () => {
    process.env.MCF_API_URL = `https://mcf-${runId}.example/v2/jobs`;
    process.env.MCF_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const job = (n: number, extra: Record<string, unknown> = {}) => ({
      uuid: `u${n}`, title: 'Kitchen Assistant', description: '<p>Prep <b>food</b></p>',
      postedCompany: { name: 'EA RECRUITMENT PTE. LTD.' }, hiringCompany: null,
      address: { isOverseas: false, districts: [{ location: 'Tampines' }] },
      salary: { minimum: 1800, maximum: 2200, type: { salaryType: 'Monthly' } },
      employmentTypes: [{ employmentType: 'Part Time' }], categories: [{ category: 'F&B' }],
      metadata: { newPostingDate: '2026-09-26', jobDetailsUrl: `https://www.mycareersfuture.gov.sg/job/fnb/kitchen-assistant-${n}` },
      ...extra,
    });
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const page = Number(new URL(String(input)).searchParams.get('page'));
      if (page === 0) return json({ total: 150, results: [job(1, { hiringCompany: { name: 'Maplebear Shining Stars Pte. Ltd.' } }), ...Array.from({ length: 99 }, (_, i) => job(100 + i))] });
      return json({ total: 150, results: Array.from({ length: 50 }, (_, i) => job(300 + i, { address: { districts: [{ location: 'Islandwide' }] } })) });
    }));

    const jobs = await inComponent('MyCareersFuture', () => fetchAllMyCareersFutureJobs());
    expect(jobs).toHaveLength(150);
    expect(jobs[0]).toMatchObject({
      name: 'Kitchen Assistant', company_name: 'Maplebear Shining Stars Pte. Ltd.', location: 'Tampines, Singapore', type: 'Part-time',
      salary_min: 1800, salary_max: 2200, salary_currency: 'SGD', salary_period: 'month', description: 'Prep food',
    });
    expect(jobs[1].company_name).toBe('Ea Recruitment Pte. Ltd.');
    expect(jobs.at(-1)?.location).toBe('Singapore');
  });
});

describe('Reed', () => {
  it('walks the whole listing with resultsToSkip, splitting queries over the 10,000-result window', async () => {
    process.env.REED_API_KEY = 'test-key';
    process.env.REED_API_URL = `https://reed-${runId}.example/api/1.0/search`;
    process.env.REED_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const queries: string[] = [];
    const job = (id: string) => ({ jobTitle: 'Van Driver', employerName: 'Pure Staff', locationName: 'Leeds', jobUrl: `https://www.reed.co.uk/jobs/van-driver/${id}`, jobDescription: 'Drive', date: '26/09/2026', fullTime: true });
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(String(input));
      const skip = Number(url.searchParams.get('resultsToSkip'));
      const who = url.searchParams.has('postedByRecruitmentAgency') ? 'agency' : url.searchParams.has('postedByDirectEmployer') ? 'direct' : 'all';
      queries.push(`${who}@${skip}`);
      if (who === 'all') return json({ totalResults: 12_000, results: [job('first')] });
      // Each slice: 150 jobs over two pages.
      const onPage = skip === 0 ? 100 : 50;
      return json({ totalResults: 150, results: Array.from({ length: onPage }, (_, i) => job(`${who}-${skip + i}`)) });
    }));

    const jobs = await inComponent('Reed', () => fetchAllReedJobs());
    expect(queries).toEqual(['all@0', 'agency@0', 'agency@100', 'direct@0', 'direct@100']);
    expect(jobs).toHaveLength(301);
    expect(jobs[0]).toMatchObject({ location: 'Leeds, United Kingdom', posted: '2026-09-26' });
  });

  it("reads a figure under a minimum-wage day's pay as an hourly rate, and a larger one as a day's", async () => {
    process.env.REED_API_KEY = 'test-key';
    process.env.REED_API_URL = `https://reed-pay-${runId}.example/api/1.0/search`;
    process.env.REED_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const job = (id: string, minimumSalary: number, maximumSalary: number) => ({ jobTitle: 'Social Worker', employerName: 'Hays', locationName: 'Leeds',
      jobUrl: `https://www.reed.co.uk/jobs/social-worker/${id}`, jobDescription: 'Support families', date: '26/09/2026', fullTime: true, minimumSalary, maximumSalary });
    vi.stubGlobal('fetch', vi.fn(async () => json({ totalResults: 3, results: [job('1', 38, 38), job('2', 250, 300), job('3', 35000, 40000)] })));
    const jobs = await inComponent('Reed', () => fetchAllReedJobs());
    expect(jobs.map((posting) => [posting.salary_min, posting.salary_period])).toEqual([[38, 'hour'], [250, 'day'], [35000, 'year']]);
  });
});

describe('UK public sector boards', () => {
  it('parses an NHS Jobs search page', () => {
    const card = `<li class="search-result" data-test="search-result"><h2><a href="/candidate/jobadvert/A2083-26-0000?keyword=" data-test="search-result-job-title"> Salaried GP </a></h2>
      <div data-test="search-result-location"><h3 class="bold"> Woodingdean Medical Centre <div class="location-font-size"> Brighton BN2 6BA </div></h3></div>
      <li data-test="search-result-salary">Salary: <strong> £46,000 a year </strong></li><li data-test="search-result-publicationDate">Date posted: <strong> 26 September 2026 </strong></li>
      <li data-test="search-result-jobType">Contract type: <strong> Permanent </strong></li><li data-test="search-result-workingPattern">Working pattern: <strong> Part time </strong></li></li>`;
    const { jobs, total } = parseNhsSearchPage(`<p>12,464 jobs found</p><ul>${card}</ul>`);
    expect(total).toBe(12_464);
    expect(jobs[0]).toMatchObject({
      title: 'Salaried GP', company: 'Woodingdean Medical Centre', location: 'Brighton BN2 6BA, United Kingdom', type: 'Part-time',
      sourceUrl: 'https://www.jobs.nhs.uk/candidate/jobadvert/A2083-26-0000', posted: '2026-09-26T12:00:00.000Z',
      description: 'Salary: £46,000 a year. Contract: Permanent. Working pattern: Part time.',
    });
  });

  it('maps a Teaching Vacancies record', () => {
    expect(mapTeachingVacancy({
      title: 'Assistant Headteacher', description: '<p>Lead the school</p>', datePosted: '2026-09-27', employmentType: ['FULL_TIME'],
      url: 'https://teaching-vacancies.service.gov.uk/jobs/assistant-headteacher-enhance-academy-trust',
      hiringOrganization: { name: 'Enhance Academy Trust' }, jobLocation: { address: { addressLocality: 'Bradford', postalCode: 'BD1 4DY' } },
    })).toMatchObject({ title: 'Assistant Headteacher', company: 'Enhance Academy Trust', location: 'Bradford, United Kingdom', type: 'Full-time', description: 'Lead the school' });
  });
});

describe('Hello Work', () => {
  it('parses result cards: title, employer, workplace, pay, dates and the posting link', () => {
    const card = (number: string, company: string, extra = '') => `<table class="kyujin"><tr><td>受付年月日</td><td>：2026年9月28日</td><td>紹介期限日</td><td>：2026年10月25日</td>
      <td>有期雇用</td><td>${extra || 'フル'}</td><td>福島県福島市</td></tr><tr><th>職種</th><td>介護スタッフ 正社員</td><td>職種解説</td></tr>
      <tr><th>仕事の内容</th><td>〇特別養護老人ホームでの介護業務</td><td>・食事介助、入浴介助</td></tr><tr><th>事業所名</th><td>${company}</td></tr>
      <tr><th>就業場所</th><td>福島県伊達郡桑折町</td></tr><tr><th>賃金</th><td>（手当等を含む）</td><td>191,780円〜249,400円</td></tr>
      <tr><th>就業時間</th><td>（1）07時00分〜16時00分</td></tr><tr><th>休日</th><td>週休二日制</td></tr><tr><th>求人番号</th><td>${number}</td></tr></table>
      <a href="./GECA110010.do?screenId=GECA110010&amp;action=dispDetailBtn&amp;kJNo=${number.replace('-', '')}&amp;kJKbn=1">詳細を表示</a>`;
    const html = `<div>検索結果 1143578件 中 1～50 件を表示</div>${card('07010-13022561', '株式会社 Ｎネット')}${card('07010-13022562', '', 'パート')}`;
    expect(parseHelloWorkTotal(html)).toBe(1_143_578);
    const [full, part] = parseHelloWorkCards(html);
    expect(full).toMatchObject({
      title: '介護スタッフ 正社員', company: '株式会社 Ｎネット', location: '福島県伊達郡桑折町, Japan', type: 'Full-time', posted: '2026-09-28',
      salaryMin: 191_780, salaryMax: 249_400, salaryCurrency: 'JPY', salaryPeriod: 'month',
      sourceUrl: 'https://www.hellowork.mhlw.go.jp/kensaku/GECA110010.do?screenId=GECA110010&action=dispDetailBtn&kJNo=0701013022561&kJKbn=1',
    });
    expect(full.description).toContain('〇特別養護老人ホームでの介護業務');
    expect(part).toMatchObject({ company: 'Employer not named', type: 'Part-time' });
  });
});

describe('Taiwan Jobs', () => {
  it('parses the open-data XML', () => {
    const record = (fields: Record<string, string>) => `<Data>${Object.entries(fields).map(([tag, value]) => `<${tag}><![CDATA[${value}]]></${tag}>`).join('')}</Data>`;
    const xml = `<?xml version='1.0' ?><DataList>${record({
      'OCCU_DESC（職務名稱）': '國貿人員', 'WK_TYPE（職務性質）': '全職', 'CJOB_NAME1（職務大類別名稱）': '業務／貿易／銷售', 'JOB_DETAIL（工作內容）': '處理國際貿易事務',
      'CITYNAME（工作地點）': '台北市中正區', 'SALARYCD（核薪方式）': '月薪', 'NT_L（薪資範圍下限）': '37000', 'NT_U（薪資範圍上限）': '50000',
      'URL_QUERY（職缺資料URL）': 'https://job.taiwanjobs.gov.tw/Internet/jobwanted/JobDetail.aspx?EMPLOYER_ID=929847&HIRE_ID=14340873',
      'COMPNAME（公司名稱）': '橙果國際企業有限公司', 'TRANDATE（職缺更新日期）': '20260506',
    })}${record({ 'OCCU_DESC（職務名稱）': '家庭照顧服務員', 'WK_TYPE（職務性質）': '兼職', 'URL_QUERY（職缺資料URL）': 'https://job.taiwanjobs.gov.tw/x?HIRE_ID=2' })}</DataList>`;
    const [trade, carer] = parseTaiwanJobs(xml);
    expect(trade).toMatchObject({
      title: '國貿人員', company: '橙果國際企業有限公司', location: '台北市中正區, Taiwan', type: 'Full-time', posted: '2026-05-06',
      salaryMin: 37_000, salaryMax: 50_000, salaryCurrency: 'TWD', salaryPeriod: 'month',
    });
    expect(carer).toMatchObject({ company: 'Employer not named', location: 'Taiwan', type: 'Part-time' });
  });
});

describe('Workforce Australia', () => {
  it('walks every industry found by probing, page by page, and maps vacancies', async () => {
    process.env.WORKFORCE_AUSTRALIA_SEARCH_URL = `https://wfa-test-${runId}.example/api/v1/global/vacancies`;
    process.env.WORKFORCE_AUSTRALIA_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const vacancy = (id: number, industry: string) => ({ result: {
      vacancyId: id, title: `Technician ${id}`, employerName: id === 3 ? '' : 'Mickala Group', description: 'Install\r\nand repair',
      creationDate: '2026-08-28T08:09:06.387', suburb: 'MACKAY', state: 'QLD', latitude: '-21.14', longitude: '149.18',
      workType: { code: id === 2 ? 'C' : 'F' }, occupation: { label: 'Mechanical Engineering Technician' }, industry: { code: industry, label: 'Engineering' },
    } });
    const pages: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(input);
      const industry = url.searchParams.get('industryCode');
      const pageSize = Number(url.searchParams.get('pageSize'));
      if (!industry) return json({ totalCount: 150, results: [] });
      const total = industry === '121' ? 150 : 0;
      if (pageSize === 1) return json({ totalCount: total, results: [] });
      pages.push(`${industry}:${url.searchParams.get('pageNumber')}`);
      return json({ totalCount: total, results: url.searchParams.get('pageNumber') === '1' ? [vacancy(1, industry), vacancy(2, industry), vacancy(3, industry)] : [vacancy(4, industry)] });
    }));

    const jobs = await inComponent('WorkforceAustralia', () => fetchAllWorkforceAustraliaJobs());
    expect(pages.sort()).toEqual(['121:1', '121:2']);
    expect(jobs).toHaveLength(4);
    expect(jobs.find((job) => job.name === 'Technician 3')?.company_name).toBe('Employer not named');
    expect(jobs.find((job) => job.name === 'Technician 1')).toMatchObject({
      company_name: 'Mickala Group', location: 'Mackay, QLD, Australia', type: 'Full-time', posted: '2026-08-28T08:09:06.387Z',
      description: 'Install and repair', source_url: 'https://www.workforceaustralia.gov.au/individuals/jobs/details/1', location_lat: -21.14,
    });
    expect(jobs.find((job) => job.name === 'Technician 2')?.type).toBe('Casual');
  });
});

describe('Job Bank', () => {
  it('reads every results page and maps the posting cards', async () => {
    process.env.JOB_BANK_SEARCH_URL = `https://jobbank-test-${runId}.example/jobsearch/jobsearch`;
    process.env.JOB_BANK_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const card = (id: number, title: string, business: string, location: string) => `<article id="article-${id}" class="action-buttons"><a href="/jobsearch/jobposting/${id}?source=searchresults" class="resultJobItem">
      <h3 class="title"><span class="flag"><span class="telework">On site</span></span><span class="noctitle"> ${title} </span></h3>
      <ul class="list-unstyled"><li class="date">September 26, 2026 </li><li class="business">${business}</li>
      <li class="location"><span class="fas fa-map-marker-alt" aria-hidden="true"></span> <span class="wb-inv">Location</span> ${location} </li>
      <li class="salary"><span class="fa fa-dollar" aria-hidden="true"></span> Salary $22.50 hourly</li></ul></a></article>`;
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const page = new URL(input).searchParams.get('page');
      const body = page === '1'
        ? `<h2>26 job postings near you</h2>${Array.from({ length: 25 }, (_, i) => card(100 + i, 'home support worker', 'YVETTE TAN', 'Nepean (ON)')).join('')}`
        : `<h2>26 job postings near you</h2>${card(200, 'cook', 'Le Bistro', 'Montréal (QC)')}`;
      return new Response(body, { status: 200, headers: { 'Content-Type': 'text/html' } });
    }));

    const jobs = await inComponent('JobBank', () => fetchAllJobBankJobs());
    expect(jobs).toHaveLength(26);
    expect(jobs[0]).toMatchObject({ name: 'Home Support Worker', company_name: 'YVETTE TAN', location: 'Nepean, ON, Canada', source_url: 'https://www.jobbank.gc.ca/jobsearch/jobposting/100' });
    expect(jobs[0].description).toBe('Salary $22.50 hourly. Work arrangement: On site');
    expect(jobs.find((job) => job.name === 'Cook')?.location).toBe('Montréal, QC, Canada');
  });

  it('rests and retries a page that stalls', async () => {
    process.env.JOB_BANK_SEARCH_URL = `https://jobbank-stall-${runId}.example/jobsearch/jobsearch`;
    process.env.JOB_BANK_REQUEST_DELAY_MS = '0';
    process.env.JOB_BANK_STALL_PAUSE_MS = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    let calls = 0;
    vi.stubGlobal('fetch', vi.fn(async () => {
      calls += 1;
      if (calls === 1) throw new Error('The operation was aborted due to timeout');
      return new Response(`<h2>1 job postings near you</h2><article id="article-300" class="action-buttons"><a href="/jobsearch/jobposting/300?source=searchresults" class="resultJobItem">
        <h3 class="title"><span class="noctitle"> cashier </span></h3><ul class="list-unstyled"><li class="date">September 26, 2026 </li><li class="business">Corner Store</li>
        <li class="location"><span class="wb-inv">Location</span> Regina (SK) </li></ul></a></article>`, { status: 200, headers: { 'Content-Type': 'text/html' } });
    }));

    const jobs = await inComponent('JobBank', () => fetchAllJobBankJobs());
    expect(jobs.map((job) => job.name)).toEqual(['Cashier']);
    expect(calls).toBe(2);
  });
});

describe('new job sources', () => {
  it('maps Workable search results', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async () => json({
      totalSize: 1,
      jobs: [{
        title: 'Data Analyst', url: `https://jobs.workable.com/view/${runId}/data-analyst`, created: '2026-09-20T10:00:00Z',
        company: { title: 'Acme' }, locations: ['Athens, Greece'], workplace: 'hybrid', employmentType: 'Full-time',
        description: '<p>Analyse data.</p>', department: 'Analytics',
      }],
    })));

    const [job] = await inComponent('WorkableSearch', () => fetchAllWorkableSearchJobs());
    expect(job).toMatchObject({ name: 'Data Analyst', company_name: 'Acme', location: 'Athens, Greece', remote: 'Hybrid', source: 'WorkableSearch' });
    expect(job.description).toContain('Analyse data.');
  });

  it('maps job-room ads, preferring English, with coordinates', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async () => json([{
      jobAdvertisement: {
        id: `ad-${runId}`, createdTime: '2026-09-25T08:00:00',
        jobContent: {
          jobDescriptions: [{ languageIsoCode: 'de', title: 'Koch', description: 'Kochen' }, { languageIsoCode: 'en', title: 'Cook', description: 'Cooking' }],
          company: { name: 'Hotel Alpina' }, employment: { permanent: true, workloadPercentageMin: '80', workloadPercentageMax: '100' },
          location: { city: 'Zermatt', cantonCode: 'VS', coordinates: { lat: '46.02', lon: '7.75' } },
        },
      },
    }], { 'x-total-count': '1' })));

    const [job] = await inComponent('JobRoom', () => fetchAllJobRoomJobs());
    expect(job).toMatchObject({ name: 'Cook', company_name: 'Hotel Alpina', location: 'Zermatt, VS, Switzerland', location_lat: 46.02, location_lon: 7.75 });
    expect(job.source_url).toBe(`https://www.job-room.ch/job-search/ad-${runId}`);
  });

  it('maps Platsbanken search results and skips removed ads', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async () => json({
      total: { value: 2 },
      hits: [
        {
          id: `se-${runId}`, webpage_url: `https://arbetsformedlingen.se/platsbanken/annonser/se-${runId}`, headline: 'Sjuksköterska',
          publication_date: '2026-09-20T09:00:00', employer: { name: 'Region Skåne' }, description: { text: 'Vård' },
          workplace_address: { municipality: 'Lund', region: 'Skåne län', country: 'Sverige', coordinates: [13.19, 55.7] },
          working_hours_type: { label: 'Deltid' },
        },
        { id: `gone-${runId}`, headline: 'Removed', employer: { name: 'X' }, removed: true },
      ],
    })));

    const jobs = await inComponent('Platsbanken', () => fetchAllPlatsbankenJobs());
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({ name: 'Sjuksköterska', company_name: 'Region Skåne', location: 'Lund, Skåne län, Sverige', type: 'Part-time', location_lat: 55.7, location_lon: 13.19 });
  });

  it('pages Himalayas by what each page returns, to the listed total', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const job = (n: number) => ({ title: `Engineer ${n}`, companyName: 'Remote Co', guid: `https://himalayas.app/jobs/${runId}-${n}` });
    const fetchMock = vi.fn(async (input: string) => {
      const offset = Number(new URL(input).searchParams.get('offset'));
      const jobs = offset === 0 ? Array.from({ length: 20 }, (_, n) => job(n)) : offset === 20 ? [job(20), job(21)] : [];
      return json({ totalCount: 22, offset, limit: 20, jobs });
    });
    vi.stubGlobal('fetch', fetchMock);

    const jobs = await inComponent('Himalayas', () => fetchAllHimalayasJobs());
    expect(jobs).toHaveLength(22);
    expect(fetchMock.mock.calls.map(([input]) => new URL(input as string).searchParams.get('offset'))).toEqual(['0', '20']);
  });
});
