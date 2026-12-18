import { afterEach, describe, expect, it, vi } from 'vitest';
import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllApplicantProJobs, mapApplicantProJob, parseApplicantProPage, parseApplicantProSiteLine } from './ApplicantProAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  deleteScraperHttpCacheRows({ source: `ApplicantProTest${runId}` });
});

const job = (id: number, city: string, state: string, overrides: Record<string, unknown> = {}) => ({
  id, title: `Tech ${id}`, city, abbreviation: state, iso3: 'USA', startDateRef: 'Sep 15, 2026', endDateRef: 'Oct 06, 2026', untilFilled: 0,
  orgTitle: 'Operations', workplaceType: null, employmentType: 'Full Time', payType: 'Hourly', payTypeFrame: 'per hour', minSalary: '18', maxSalary: '24',
  jobUrl: `https://acme.applicantpro.com/jobs/${id}`, ...overrides,
});

describe('ApplicantPro', () => {
  it('reads site lines and the site page', () => {
    expect(parseApplicantProSiteLine('MavisTire')).toEqual({ site: 'mavistire' });
    expect(parseApplicantProSiteLine('coptx|City of Pasadena, TX')).toEqual({ site: 'coptx', name: 'City of Pasadena, TX' });
    // isolved's own domain: isolvedhire.txt lines, or a full host.
    expect(parseApplicantProSiteLine('aaaswfl', 'isolvedhire.com')).toEqual({ site: 'aaaswfl', domain: 'isolvedhire.com' });
    expect(parseApplicantProSiteLine('AAASWFL.isolvedhire.com|Area Agency on Aging')).toEqual({ site: 'aaaswfl', name: 'Area Agency on Aging', domain: 'isolvedhire.com' });
    expect(parseApplicantProSiteLine('coptx.applicantpro.com')).toEqual({ site: 'coptx' });
    expect(parseApplicantProSiteLine('bcvjobs.recruitpro.com', 'isolvedhire.com')).toEqual({ site: 'bcvjobs', domain: 'recruitpro.com' });
    expect(parseApplicantProSiteLine('acme.example.com')).toBeNull();
    const html = `courierCurrentRouteData = {"domain_id":"1148","career_site_name":"Mavis Tire Supply","organization_name":"Mavis"}; { componentData: { organizationId : 950, domainId : 1148 } }`;
    expect(parseApplicantProPage(html)).toEqual({ domainId: '1148', name: 'Mavis Tire Supply' });
    expect(parseApplicantProPage('<html>no list</html>')).toBeNull();
  });

  it('maps a posting with pay and a closing date', () => {
    expect(mapApplicantProJob({ site: 'acme' }, 'Acme Tire', job(7, 'Johnston', 'RI'))).toMatchObject({
      title: 'Tech 7', company: 'Acme Tire', location: 'Johnston, RI, US', type: 'Full-time', sourceUrl: 'https://acme.applicantpro.com/jobs/7',
      posted: new Date('Sep 15, 2026').toISOString(), salaryMin: 18, salaryMax: 24, salaryPeriod: 'hour',
      meta: [['department', 'Operations'], ['closing', new Date('Oct 06, 2026').toISOString().slice(0, 10)]],
    });
    expect(mapApplicantProJob({ site: 'acme' }, 'Acme', job(8, 'Provo', 'UT', { untilFilled: 1, minSalary: '', maxSalary: '' }))?.meta).toEqual([['department', 'Operations']]);
    expect(mapApplicantProJob({ site: 'acme', domain: 'isolvedhire.com' }, 'Acme', job(9, 'Provo', 'UT', { jobUrl: undefined }))?.sourceUrl).toBe('https://acme.isolvedhire.com/jobs/9');
  });

  it('splits a site over the 300-posting list by state, then city', async () => {
    const site = `acme${runId.replace(/[^a-z0-9]/g, '')}`;
    process.env.APPLICANTPRO_SITES = site;
    process.env.APPLICANTPRO_PAGE_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const many = (state: string, from: number, count: number) => Array.from({ length: count }, (_, i) => job(from + i, `City${(from + i) % 2}`, state));
    const ny = [...many('NY', 1000, 250), ...many('NY', 2000, 250)];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(input);
      if (url.pathname === '/jobs/') return new Response('{ componentData: { domainId : 42 } } "career_site_name":"Acme Tire"', { status: 200 });
      if (url.pathname.endsWith('/search-filters/all')) {
        return new Response(JSON.stringify({ stateId: [{ id: '', text: 'State' }, { id: 33, text: 'New York' }, { id: 40, text: 'Rhode Island' }], city: [{ id: 'City0', text: 'City0' }, { id: 'City1', text: 'City1' }] }), { status: 200 });
      }
      const params = JSON.parse(url.searchParams.get('getParams') ?? '{}');
      const pool = params.stateId === 40 ? many('RI', 1, 20) : params.stateId === 33 ? ny
        : params.city ? [...ny, ...many('RI', 1, 20)].filter((entry) => entry.city === params.city) : [...ny, ...many('RI', 1, 20)];
      return new Response(JSON.stringify({ success: true, data: { jobs: pool.slice(0, 300), jobCount: pool.length } }), { status: 200 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `ApplicantProTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllApplicantProJobs());
    expect(jobs).toHaveLength(520);
  });

  it('reads an isolvedhire.com site from its own host', async () => {
    const site = `iso${runId.replace(/[^a-z0-9]/g, '')}`;
    process.env.APPLICANTPRO_SITES = `${site}.isolvedhire.com`;
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    const hosts = new Set<string>();
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(input);
      hosts.add(url.host);
      if (url.pathname === '/robots.txt') return new Response('', { status: 404 });
      if (url.pathname === '/jobs/') return new Response('{ componentData: { domainId : 7 } } "career_site_name":"Area Agency on Aging"', { status: 200 });
      return new Response(JSON.stringify({ success: true, data: { jobs: [job(5, 'Fort Myers', 'FL', { jobUrl: undefined })], jobCount: 1 } }), { status: 200 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `ApplicantProTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllApplicantProJobs());
    expect(jobs).toHaveLength(1);
    expect(jobs[0]).toMatchObject({ company_name: 'Area Agency on Aging' });
    expect(jobs[0].source_url).toBe(`https://${site}.isolvedhire.com/jobs/5`);
    expect([...hosts]).toEqual([`${site}.isolvedhire.com`]);
  });
});
