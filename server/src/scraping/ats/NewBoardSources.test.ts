import { afterEach, describe, expect, it, vi } from 'vitest';

// Board lists come from env in these tests, never from the real discovery files; a test can name boards.
const boardNames = vi.hoisted(() => new Map<string, string>());
vi.mock('../core/CompanySlugDiscovery.js', () => ({
  getDiscoveredCompanySlugs: () => [],
  getDiscoveredBoardNames: () => boardNames,
  readPlatformDiscoveryLines: () => [],
}));

import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllBambooJobs } from './BambooAPI.js';
import { fetchAllIcimsJobs, icimsNamedEmployers } from './ICimsAPI.js';
import { fetchAllOracleRecruitingJobs } from './OracleRecruitingAPI.js';
import { extractPaylocityPageData, fetchAllPaylocityJobs } from './PaylocityAPI.js';
import { fetchAllPersonioJobs } from './PersonioAPI.js';
import { fetchAllTeamtailorJobs } from './TeamtailorAPI.js';
import { fetchAllUkgJobs } from './UkgAPI.js';
import { chooseWorkdaySplit, fetchAllWorkdayJobs, packWorkdayValues } from './WorkdayAPI.js';
import { fetchAllPhenomJobs } from './PhenomAPI.js';
import { parseSuccessFactorsPage } from './SuccessFactorsAPI.js';
import { mapTaleoRequisition } from './TaleoAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };
const testSources = new Set<string>();

// Cached pages are tagged with this per-run source, so cleanup never touches real cached pages.
function inComponent<T>(name: string, callback: () => Promise<T>): Promise<T> {
  const source = `${name}Test${runId}`;
  testSources.add(source);
  return runWithScrapeRunContext({ componentName: source, deadlineMs: Date.now() + 120_000, httpCacheTtlMs: null }, callback);
}

function respond(routes: Array<[RegExp, () => Response]>) {
  return vi.fn(async (input: string) => {
    const route = routes.find(([pattern]) => pattern.test(String(input)));
    return route ? route[1]() : new Response('not found', { status: 404 });
  });
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
const html = (body: string) => new Response(body, { status: 200, headers: { 'Content-Type': 'text/html' } });

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  for (const source of testSources) deleteScraperHttpCacheRows({ source });
});

describe('new ATS board sources', () => {
  it('BambooHR: list + detail + company name, and redirects count as missing boards', async () => {
    const slug = `bb${runId}`;
    process.env.BAMBOO_BOARDS = `${slug},gone${runId}`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', respond([
      [new RegExp(`${slug}\\.bamboohr\\.com/careers/list$`), () => json({ result: [{ id: '7', jobOpeningName: 'HVAC Technician', employmentStatusLabel: 'Full-Time', location: { city: 'Phoenix', state: 'Arizona' } }] })],
      [new RegExp(`${slug}\\.bamboohr\\.com/careers/7/detail$`), () => json({ result: { jobOpening: { description: '<p>Fix things</p>', datePosted: '2026-09-01', compensation: '$60k', location: { city: 'Phoenix', state: 'Arizona', addressCountry: 'United States' } } } })],
      [new RegExp(`${slug}\\.bamboohr\\.com/careers$`), () => html('<meta property="og:site_name" content="Air Control &amp; Co">')],
      [new RegExp(`gone${runId}`), () => new Response(null, { status: 302, headers: { Location: 'https://www.bamboohr.com/' } })],
    ]));

    const [job] = await inComponent('Bamboo', () => fetchAllBambooJobs());
    expect(job).toMatchObject({ name: 'HVAC Technician', company_name: 'Air Control & Co', location: 'Phoenix, Arizona, United States', posted: '2026-09-01' });
    expect(job.description).toContain('Compensation: $60k');
  });

  it('Teamtailor: maps the JSON Feed with its JobPosting data', async () => {
    const slug = `tt${runId}`;
    process.env.TEAMTAILOR_BOARDS = slug;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', respond([[new RegExp(`${slug}\\.teamtailor\\.com/jobs\\.json$`), () => json({
      title: 'Edge of Talent',
      items: [{ title: 'Konsult', url: `https://${slug}.teamtailor.com/jobs/1-konsult`, date_published: '2026-09-22T16:11:27+02:00', content_html: '<p>Hej</p>',
        _jobposting: { hiringOrganization: { name: 'Edge of Talent AB' }, jobLocation: [{ address: { addressLocality: 'Stockholm', addressCountry: 'SE' } }], employmentType: 'FULL_TIME' } }],
    })]]));

    const [job] = await inComponent('Teamtailor', () => fetchAllTeamtailorJobs());
    expect(job).toMatchObject({ name: 'Konsult', company_name: 'Edge of Talent AB', location: 'Stockholm, SE', type: 'Full-time' });
  });

  it('Oracle Recruiting: pages requisitions and names the employer from the careers page', async () => {
    const host = `orc${runId}`;
    process.env.ORACLE_RECRUITING_BOARDS = `${host}|us2|CX_1`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', respond([
      [/recruitingCEJobRequisitions/, () => json({ items: [{ TotalJobsCount: 1, requisitionList: [{ Id: '42', Title: 'Support Engineer', PostedDate: '2026-09-26', PrimaryLocation: 'Kansas City, MO, United States', ShortDescriptionStr: 'Help customers' }] }] })],
      [/CandidateExperience\/en\/sites\/CX_1$/, () => html('<meta property="og:site_name" content="Oracle">')],
    ]));

    const [job] = await inComponent('OracleRecruiting', () => fetchAllOracleRecruitingJobs());
    expect(job).toMatchObject({ name: 'Support Engineer', company_name: 'Oracle', location: 'Kansas City, MO, United States' });
    expect(job.source_url).toBe(`https://${host}.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/42`);
  });

  it('Oracle Recruiting: a site on the default title names no employer; the list\'s name wins', async () => {
    const host = `orcd${runId}`;
    process.env.ORACLE_RECRUITING_BOARDS = `${host}|us2|CX_1,${host}|us2|CX_2|S&C Electric Company`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', respond([
      [/recruitingCEJobRequisitions.*siteNumber%3DCX_1/, () => json({ items: [{ TotalJobsCount: 2, requisitionList: [
        { Id: '1', Title: 'Nurse', PostedDate: '2026-09-26', PrimaryLocation: 'Boston, MA' },
        { Id: '3', Title: 'Welder', PostedDate: '2026-09-26', PrimaryLocation: 'Chicago, IL' }] }] })],
      [/recruitingCEJobRequisitions/, () => json({ items: [{ TotalJobsCount: 2, requisitionList: [
        { Id: '2', Title: 'Machinist', PostedDate: '2026-09-26', PrimaryLocation: 'Chicago, IL' },
        { Id: '3', Title: 'Welder', PostedDate: '2026-09-26', PrimaryLocation: 'Chicago, IL' }] }] })],
      [/CandidateExperience\/en\/sites\/CX_\d$/, () => html('<meta property="og:site_name" content="Candidate Experience site">')],
    ]));

    const jobs = await inComponent('OracleRecruiting', () => fetchAllOracleRecruitingJobs());
    // Both of the tenant's sites are read; the requisition both list is one job, under the named site.
    expect(Object.fromEntries(jobs.map((job) => [job.name, job.company_name]))).toEqual({ Nurse: 'Employer not named', Machinist: 'S&C Electric Company', Welder: 'S&C Electric Company' });
    expect(jobs.find((job) => job.name === 'Welder')?.source_url).toContain('/sites/CX_2/job/3');
  });

  it('Oracle Recruiting: splits a site over the 10,000-result window by a facet covering it', async () => {
    const host = `orcsplit${runId}`;
    // A name in the board line replaces the site's title ("Dollar Co External Career Site").
    process.env.ORACLE_RECRUITING_BOARDS = `${host}|us2|CX_1|Dollar Co`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const finders: string[] = [];
    const requisition = (id: string) => ({ Id: id, Title: 'Store Associate', PostedDate: '2026-09-20', PrimaryLocation: 'Nashville, TN, United States' });
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = String(input);
      if (/CandidateExperience\/en\/sites\/CX_1$/.test(url)) return html('<meta property="og:site_name" content="Dollar Co External Career Site">');
      if (!url.includes(`${host}.fa.us2`)) return new Response('not found', { status: 404 });
      const finder = decodeURIComponent(new URL(url).searchParams.get('finder') ?? '');
      finders.push(finder.replace(/^findReqs;siteNumber=CX_1,/, '').replace(/,sortBy=POSTING_DATES_DESC$/, ''));
      const category = finder.match(/selectedCategoriesFacet=(\w+)/)?.[1];
      if (category) return json({ items: [{ TotalJobsCount: 1, requisitionList: [requisition(`cat-${category}`), requisition('shared')] }] });
      // The site: 15,000 postings; a parent location (United States) can't split it, the categories can.
      return json({ items: [{
        TotalJobsCount: 15_000,
        requisitionList: [requisition('first')],
        locationsFacet: [{ Id: 1, Name: 'United States', TotalCount: 15_000 }, { Id: 2, Name: 'TN, United States', TotalCount: 900 }],
        categoriesFacet: [{ Id: 10, Name: 'Associate', TotalCount: 9_000 }, { Id: 11, Name: 'Store Management', TotalCount: 6_000 }],
      }] });
    }));

    const jobs = await inComponent('OracleRecruiting', () => fetchAllOracleRecruitingJobs());
    const slices = finders.map((finder) => finder.match(/selected\w+=\w+/)?.[0]).filter(Boolean);
    expect(slices.sort()).toEqual(['selectedCategoriesFacet=10', 'selectedCategoriesFacet=11']);
    expect(jobs.map((job) => job.source_url.split('/job/')[1]).sort()).toEqual(['cat-10', 'cat-11', 'first', 'shared']);
    expect(new Set(jobs.map((job) => job.company_name))).toEqual(new Set(['Dollar Co']));
  });

  it('Workday: splits a board over the 2,000-result cap by the facet with the smallest values', async () => {
    const tenant = `wd${runId}`;
    process.env.WORKDAY_BOARDS = `${tenant}:External:wd1`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const facets = [
      { facetParameter: 'timeType', values: [{ id: 'full', count: 2500 }, { id: 'part', count: 1000 }] },
      { facetParameter: 'jobFamilyGroup', values: [{ id: 'retail', count: 1500 }, { id: 'pharmacy', count: 1200 }, { id: 'drivers', count: 800 }] },
      // Truncated like Workday's 55-value lists: covers too few jobs to split by.
      { facetParameter: 'Job_Profiles', values: [{ id: 'cashier', count: 300 }, { id: 'stocker', count: 200 }] },
      { facetParameter: 'locationMainGroup', values: [{ facetParameter: 'locationCountry', values: [{ id: 'us', count: 3400 }, { id: 'ca', count: 100 }] }] },
    ];
    const queries: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (!String(input).includes(`${tenant}.wd1.myworkdayjobs.com`)) return new Response('not found', { status: 404 });
      const body = JSON.parse(String(init?.body));
      const family = body.appliedFacets.jobFamilyGroup?.[0] ?? 'all';
      queries.push(`${family}@${body.offset}`);
      if (family === 'all') return json({ total: 2000, jobPostings: [{ title: 'Any', externalPath: '/job/any' }], facets });
      // Each slice: 21 jobs over two pages; one pharmacy job is also listed under retail.
      const postings = Array.from({ length: 21 }, (_, n) => ({ title: `${family} ${n}`, externalPath: family === 'pharmacy' && n === 0 ? '/job/retail-0' : `/job/${family}-${n}`, locationsText: 'Bentonville, AR' }));
      return json({ total: 21, jobPostings: postings.slice(body.offset, body.offset + 20), facets: [] });
    }));

    const jobs = await inComponent('Workday', () => fetchAllWorkdayJobs());
    expect(jobs).toHaveLength(62);
    expect(queries).toEqual(['all@0', 'retail@0', 'retail@20', 'pharmacy@0', 'pharmacy@20', 'drivers@0', 'drivers@20']);
    expect(jobs[0].source_url).toBe(`https://${tenant}.wd1.myworkdayjobs.com/External/job/retail-0`);
  });

  it('Workday: packs a facet\'s values into queries of up to 1,500 jobs, a bigger value alone', () => {
    expect(packWorkdayValues([{ id: 'a', count: 900 }, { id: 'b', count: 700 }, { id: 'c', count: 600 }, { id: 'd', count: 5000 }, { id: 'e', count: 80 }]))
      .toEqual([['d'], ['a', 'c'], ['b', 'e']]);
    // O'Reilly's 5,959 city values (at most 93 jobs each) become a dozen queries, not thousands.
    const cities = Array.from({ length: 5959 }, (_, n) => ({ id: `city-${n}`, count: 1 + (n % 6) }));
    const bins = packWorkdayValues(cities);
    expect(bins.length).toBeLessThan(20);
    expect(bins.flat()).toHaveLength(5959);
  });

  it('Workday: asks for a packed query\'s places together, and halves one that still reaches the cap', async () => {
    const tenant = `wdpack${runId}`;
    process.env.WORKDAY_BOARDS = `${tenant}:External:wd1`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    // 3,000 jobs in six cities; the first packed query (three cities) still reports 2,000: jobs listed in two of them.
    const cities = ['c1', 'c2', 'c3', 'c4', 'c5', 'c6'].map((id) => ({ id, count: 500 }));
    const facets = [{ facetParameter: 'locations', values: cities }];
    const queries: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (!String(input).includes(`${tenant}.wd1.myworkdayjobs.com`)) return new Response('not found', { status: 404 });
      const body = JSON.parse(String(init?.body));
      const places: string[] = body.appliedFacets.locations ?? [];
      queries.push(`${places.join('+') || 'all'}@${body.offset}`);
      if (places.length === 0) return json({ total: 3000, jobPostings: [{ title: 'Any', externalPath: '/job/any' }], facets });
      if (places.length === 3 && places.includes('c1')) return json({ total: 2000, jobPostings: [], facets });
      const postings = places.map((place) => ({ title: `Job ${place}`, externalPath: `/job/${place}`, locationsText: place }));
      return json({ total: postings.length, jobPostings: postings, facets: [] });
    }));
    const jobs = await inComponent('Workday', () => fetchAllWorkdayJobs());
    expect(queries).toEqual(['all@0', 'c1+c2+c3@0', 'c1+c2@0', 'c3@0', 'c4+c5+c6@0']);
    expect(jobs.map((job) => job.source_url.split('/job/')[1]).sort()).toEqual(['c1', 'c2', 'c3', 'c4', 'c5', 'c6']);
  });

  it('Workday: splits only by facets covering the whole query, preferring near-complete ones', () => {
    const response = (facets: unknown[]) => ({ total: 2000, facets } as Parameters<typeof chooseWorkdaySplit>[0]);
    // State lists stop at 55 values: 97% coverage loses to a complete facet with bigger values.
    expect(chooseWorkdaySplit(response([
      { facetParameter: 'state', values: [{ id: 'a', count: 500 }, { id: 'b', count: 470 }] },
      { facetParameter: 'family', values: [{ id: 'x', count: 600 }, { id: 'y', count: 400 }] },
    ]), {})?.parameter).toBe('family');
    // The facet already applied lists board-wide counts; one value covering everything can't split.
    expect(chooseWorkdaySplit(response([
      { facetParameter: 'family', values: [{ id: 'x', count: 600 }, { id: 'y', count: 400 }] },
      { facetParameter: 'country', values: [{ id: 'us', count: 1000 }, { id: 'ca', count: 0 }] },
    ]), { family: ['x'] })).toBeNull();
  });

  it('Phenom: splits a site over the 10,000-result window by state, maps jobs and skips countries with their own source', async () => {
    const host = `careers.ph${runId}.example`;
    process.env.PHENOM_SITES = `${host}|global/en|Diner Co`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const searches: string[] = [];
    const job = (id: string, extra: Record<string, unknown> = {}) => ({
      jobId: id, title: 'Server / Host', descriptionTeaser: 'Serve guests.', city: 'Austin', state: 'Texas', country: 'United States of America',
      cityStateCountry: 'Austin, Texas, United States of America', latitude: '30.26', longitude: '-97.74', remote: 'Onsite', type: 'Part time',
      category: 'Restaurant', postedDate: '2026-09-20T00:00:00.000+0000', ...extra,
    });
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (!String(input).startsWith(`https://${host}/widgets`)) return new Response('not found', { status: 404 });
      const body = JSON.parse(String(init?.body));
      const state = body.selected_fields.state?.[0] ?? 'all';
      searches.push(`${state}@${body.from}`);
      if (state === 'all') {
        return json({ refineSearch: { totalHits: 12_000, data: { jobs: [job('x')], aggregations: [
          { field: 'country', value: { 'United States of America': 11_000, Germany: 1_000 } },
          { field: 'state', value: { Texas: 6_000, Bayern: 1_000, California: 5_000 } },
        ] } } });
      }
      if (state === 'Bayern') return json({ refineSearch: { totalHits: 1, data: { jobs: [job('de-1', { city: 'München', state: 'Bayern', country: 'Germany' })] } } });
      const jobs = body.from === 0
        ? [job(`${state}-1`), job(`${state}-2`, { multi_location_array: [{ location: 'Austin, Texas' }, { location: 'Dallas, Texas' }] })]
        : [];
      return json({ refineSearch: { totalHits: 2, data: { jobs } } });
    }));

    const jobs = await inComponent('Phenom', () => fetchAllPhenomJobs());
    // The country facet's biggest value (11,000) is over the window; state's (6,000) isn't.
    expect(searches).toEqual(['all@0', 'Texas@0', 'Bayern@0', 'California@0']);
    expect(jobs).toHaveLength(4);
    expect(jobs[0]).toMatchObject({
      name: 'Server / Host', company_name: 'Diner Co', location: 'Austin, Texas, United States of America', type: 'Part-time',
      posted: '2026-09-20T00:00:00.000Z', location_lat: 30.26, location_lon: -97.74,
    });
    expect(jobs[0].source_url).toBe(`https://${host}/global/en/job/Texas-1/Server-Host`);
    expect(jobs[1].location).toBe('Austin, Texas; Dallas, Texas; United States of America');
  });

  it('SuccessFactors: reads both search page layouts', () => {
    const site = { host: 'jobs.example.com', name: 'Example Foods' };
    const table = `<tr class="data-row"><td class="colTitle"><span class="jobTitle hidden-phone"><a href="/job/Paducah-Truck-Driver-KY-42001/1388122200/" class="jobTitle-link">Truck Driver - Home Daily</a></span>
      <div class="jobdetail-phone"><a class="jobTitle-link" href="/job/Paducah-Truck-Driver-KY-42001/1388122200/">Truck Driver - Home Daily</a></div></td>
      <td class="colLocation"><span class="jobLocation"> Paducah, KY, US, 42001 </span></td><td class="colDate"><span class="jobDate visible-phone">Sep 27, 2026 </span></td></tr>`;
    const tiles = `<a class="jobTitle-link fontcolor" href="/job/Camp-Hill-Line-Operator-PA-17001/1396382300/"> Line Operator, Part Time </a>
      <div id="job-1396382300-desktop-section-location-value">Camp Hill, Pennsylvania, US, 17001 </div><div id="job-1396382300-desktop-section-date-value">Sep 26, 2026</div>`;
    const [driver] = parseSuccessFactorsPage(site, table);
    const [operator] = parseSuccessFactorsPage(site, tiles);
    expect(driver).toMatchObject({ title: 'Truck Driver - Home Daily', company: 'Example Foods', location: 'Paducah, KY, US, 42001', sourceUrl: 'https://jobs.example.com/job/Paducah-Truck-Driver-KY-42001/1388122200/' });
    expect(Date.parse(String(driver.posted))).toBe(Date.parse('Sep 27, 2026'));
    expect(operator).toMatchObject({ title: 'Line Operator, Part Time', location: 'Camp Hill, Pennsylvania, US, 17001', type: 'Part-time' });
    const multi = table.replace(' Paducah, KY, US, 42001 ', 'TALLAHASSEE, FL, US, 32301 +13 more&hellip;');
    expect(parseSuccessFactorsPage(site, multi)[0].location).toBe('TALLAHASSEE, FL, US, 32301');
  });

  it('Taleo: maps job board rows, reading places from their location columns', () => {
    const site = { tenant: 'valero', portal: '101430233', name: 'Valero' };
    expect(mapTaleoRequisition(site, { jobId: '313398', contestNo: '26001DX', column: ['Operator Trainee', '["US-TX-Port Arthur","US-TX-Houston"]', 'Sep 23, 2026'], locationsColumns: [1] })).toMatchObject({
      title: 'Operator Trainee', company: 'Valero', location: 'Port Arthur, TX, US; Houston, TX, US',
      sourceUrl: 'https://valero.taleo.net/careersection/jobdetail.ftl?job=26001DX&lang=en', posted: new Date(Date.parse('Sep 23, 2026')).toISOString(),
    });
  });

  it('Paylocity: reads window.pageData and skips internal postings', async () => {
    const guid = `00000000-0000-4000-8000-${runId.slice(-12).padStart(12, '0')}`;
    process.env.PAYLOCITY_BOARDS = guid;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const pageData = { Jobs: [
      { JobId: 1, JobTitle: 'Crew Member', PublishedDate: '2026-09-24T11:58:40-05:00', Description: 'Serve {burgers}', JobLocation: { Address: { City: 'New Bedford', StateCode: 'MA' } } },
      { JobId: 2, JobTitle: 'Internal Only', IsInternal: true },
    ] };
    vi.stubGlobal('fetch', respond([[new RegExp(guid), () => html(`<title>JSC Management Group - Job Opportunities</title><script>window.pageData = ${JSON.stringify(pageData)};</script>`)]]));

    expect(extractPaylocityPageData(`window.pageData = {"a":"}"};`)).toEqual({ a: '}' });
    const jobs = await inComponent('Paylocity', () => fetchAllPaylocityJobs());
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({ name: 'Crew Member', company_name: 'JSC Management Group', location: 'New Bedford, MA' });
  });

  it('Paylocity: the list\'s name beats a default page title; titles are decoded', async () => {
    const [named, titled, untitled] = ['1', '2', '3'].map((n) => `00000000-0000-4000-800${n}-${runId.slice(-12).padStart(12, '0')}`);
    process.env.PAYLOCITY_BOARDS = [named, titled, untitled].join(',');
    boardNames.set(named, 'Barcelona Wine Bar');
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const page = (title: string, id: number) => html(`<title>${title} - Job Opportunities</title><script>window.pageData = ${JSON.stringify({ Jobs: [{ JobId: id, JobTitle: `Job ${id}` }] })};</script>`);
    vi.stubGlobal('fetch', respond([
      [new RegExp(named), () => page('DO NOT USE - ALL JOBS', 1)],
      [new RegExp(titled), () => page('Ram Restaurant &amp; Brewery', 2)],
      [new RegExp(untitled), () => page('All Jobs', 3)],
    ]));

    const jobs = await inComponent('Paylocity', () => fetchAllPaylocityJobs());
    expect(Object.fromEntries(jobs.map((job) => [job.name, job.company_name]))).toEqual({
      'Job 1': 'Barcelona Wine Bar', 'Job 2': 'Ram Restaurant & Brewery', 'Job 3': 'Employer not named',
    });
    boardNames.clear();
  });

  it('Personio: a closed account\'s redirect counts as a missing board, not a rate limit', async () => {
    const slug = `ps${runId}`;
    process.env.PERSONIO_BOARDS = `gone${runId},${slug}`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const xml = `<workzag-jobs><position><id>9</id><subcompany>Acme GmbH</subcompany><office>Berlin</office><name>Werkstudent Marketing</name>
      <jobDescriptions><jobDescription><name>Aufgaben</name><value><![CDATA[<p>Kampagnen</p>]]></value></jobDescription></jobDescriptions></position></workzag-jobs>`;
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
      if (String(input).includes(`gone${runId}`)) {
        // Following the redirect lands on personio.com, which answers bots with 429.
        return init?.redirect === 'manual'
          ? new Response(null, { status: 307, headers: { Location: 'https://personio.com' } })
          : new Response('blocked', { status: 429 });
      }
      return new Response(xml, { status: 200, headers: { 'Content-Type': 'text/xml' } });
    }));

    const jobs = await inComponent('Personio', () => fetchAllPersonioJobs());
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({ name: 'Werkstudent Marketing', company_name: 'Acme GmbH', location: 'Berlin' });
    expect(jobs[0].description).toContain('Aufgaben: Kampagnen');
  });

  it('iCIMS: parses job cards across pages and names the employer from the page title', async () => {
    const host = `careers-ic${runId}`;
    process.env.ICIMS_TENANTS = host;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const card = (id: number, title: string, location: string) => `<li class="iCIMS_JobCardItem"> <div class="row">
      <div class="col-xs-6 header left"> <span class="sr-only field-label">Job Locations</span> <span > ${location}</span> </div>
      <div class="col-xs-6 header right"> <span class="sr-only field-label">Post Date</span> <span title="9/25/2026 1:20 PM"> 1 day ago</span> </div>
      <div class="col-xs-12 title"> <a href="https://${host}.icims.com/jobs/${id}/aide/job?in_iframe=1" class="iCIMS_Anchor"> <h3 > ${title}</h3> </a> </div>
      <div class="col-xs-12 description"> About Us: &nbsp;We help people &ndash; daily.</div> </div> </li>`;
    const page = (n: number, cards: string) => `<html><head><title>Athletico Physical Therapy Careers | Job Listings at Athletico</title></head><body>
      <div>Page ${n} of 2</div><ul class="container-fluid iCIMS_JobsTable">${cards}</ul></body></html>`;
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const pr = new URL(input).searchParams.get('pr');
      return html(pr === '0' ? page(1, card(1, 'Physical Therapy Aide', 'US-IL-Bannockburn')) : page(2, card(2, 'Clinic Manager', 'US-Remote')));
    }));

    const jobs = await inComponent('iCIMS', () => fetchAllIcimsJobs());
    expect(jobs).toHaveLength(2);
    expect(jobs[0]).toMatchObject({ name: 'Physical Therapy Aide', company_name: 'Athletico', location: 'Bannockburn, IL, US', source_url: `https://${host}.icims.com/jobs/1/aide/job` });
    expect(jobs[0].description).toBe('About Us: We help people – daily.');
    expect(new Date(String(jobs[0].posted)).getDate()).toBe(25);
    expect(jobs[1]).toMatchObject({ name: 'Clinic Manager', location: 'Remote, US', remote: 'Remote' });
  });

  it('iCIMS: reads employer names given in the discovery file', () => {
    const names = icimsNamedEmployers(['careers-ovg', 'jobs-mb2dental|MB2 Dental', 'https://External-CanonCareers.icims.com/jobs|Canon U.S.A.']);
    expect([...names]).toEqual([['jobs-mb2dental', 'MB2 Dental'], ['external-canoncareers', 'Canon U.S.A.']]);
  });

  it('UKG: pages search results and takes the employer from the logo alt text', async () => {
    const guid = `11111111-1111-4111-8111-${runId.slice(-12).padStart(12, '0')}`;
    process.env.UKG_BOARDS = `recruiting|ALP${runId}|${guid}`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', respond([
      [/LoadSearchResults$/, () => json({ totalCount: 1, opportunities: [{ Id: 'op-1', Title: 'Director', FullTime: true, PostedDate: '2026-09-25T16:17:24Z', BriefDescription: 'Lead',
        Locations: [{ Address: { City: 'Auburn Hills', State: { Code: 'MI' }, Country: { Name: 'United States' } }, Coordinates: { Latitude: 42.69, Longitude: -83.26 } }] }] })],
      [/JobBoard\/[^/]+\/$/, () => html('<img alt="Alps Alpine (North America), Inc. " data-automation="navbar-small-logo">')],
    ]));

    const [job] = await inComponent('UKG', () => fetchAllUkgJobs());
    expect(job).toMatchObject({ name: 'Director', company_name: 'Alps Alpine (North America), Inc.', location: 'Auburn Hills, MI, United States', location_lat: 42.69 });
  });
});

describe('Taleo places', () => {
  it('reorders country-coded places and keeps site names as written', async () => {
    const { mapTaleoRequisition } = await import('./TaleoAPI.js');
    const site = { tenant: 'aa308', portal: '1', name: 'Wichita Public Schools' };
    const job = (place: string) => mapTaleoRequisition(site, { contestNo: '1', column: ['Custodian', JSON.stringify([place])], locationsColumns: [1] });
    expect(job('US-TX-Port Arthur')?.location).toBe('Port Arthur, TX, US');
    expect(job('Gordon Parks Academy K-8')?.location).toBe('Gordon Parks Academy K-8');
  });
});
