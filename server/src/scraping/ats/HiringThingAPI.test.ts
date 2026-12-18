import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { gzipSync } from 'node:zlib';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const net = vi.hoisted(() => ({ pages: new Map<string, { status: number; body: string | Buffer }>(), requested: [] as string[], touched: [] as string[] }));

vi.mock('../core/httpCache/ScraperHttpCache.js', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../core/httpCache/ScraperHttpCache.js')>();
  const { RateLimitedScrapeError } = await import('../core/httpCache/ScraperHttpErrors.js');
  return {
    ...actual,
    scraperFetch: async (url: string) => {
      net.requested.push(url);
      const page = net.pages.get(url);
      if (page?.status === 403) throw new RateLimitedScrapeError(403, url, 'GET');
      return new Response((page?.body ?? 'not found') as BodyInit, { status: page?.status ?? 404 });
    },
  };
});
vi.mock('../db/ScrapedJobsDb.js', () => ({ touchScrapedJobKeys: (_component: string, keys: string[]) => { net.touched.push(...keys); } }));
vi.mock('../core/ScrapeRunContext.js', () => ({
  emitPartialScrapedJobs: async () => undefined,
  getScrapeHttpCacheSettings: () => null,
  isScrapeDeadlineReached: () => false,
  reportScrapeIncomplete: () => undefined,
}));
vi.mock('../core/PortalIngestionUtils.js', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../core/PortalIngestionUtils.js')>();
  return { ...actual, normalizeJobsWithCoordinates: async (_source: string, jobs: Array<{ sourceUrl: string; company: string; title: string }>) => jobs.map((job) => ({ source_url: job.sourceUrl, company: job.company, title: job.title })) };
});

const { HIRINGTHING_SITEMAP_INDEX, fetchAllHiringThingJobs, readHiringThingIndex, readHiringThingJobPage, readHiringThingSitemap } = await import('./HiringThingAPI.js');

const posting = (organization = 'Structures, Inc.', extra = '') => `<html><head>${extra}<script type="application/ld+json">{"@context":"http://schema.org","@type":"JobPosting",
  "title":"Crane Operator","datePosted":"2026-10-01","employmentType":"FULL_TIME","hiringOrganization":{"@type":"Organization","name":"${organization} "},
  "jobLocation":{"@type":"Place","address":{"addressLocality":"Cayce","addressRegion":"SC","addressCountry":"US"}},
  "description":"<p>Operate cranes.</p>"}</script></head><body></body></html>`;

describe('HiringThing sitemaps and job pages', () => {
  it('lists the customer sitemaps of the index', () => {
    const index = `<sitemapindex><sitemap><loc>https://s3.amazonaws.com/b/sitemaps/cid_1_sitemap.xml.gz</loc><lastmod>2026-10-10T13:15:17Z</lastmod></sitemap>
      <sitemap><loc>https://s3.amazonaws.com/b/sitemaps/cid_2_sitemap.xml.gz</loc></sitemap></sitemapindex>`;
    expect(readHiringThingIndex(index)).toEqual(['https://s3.amazonaws.com/b/sitemaps/cid_1_sitemap.xml.gz', 'https://s3.amazonaws.com/b/sitemaps/cid_2_sitemap.xml.gz']);
  });

  it('keeps job pages only, each job once by site and id, on white-label domains too', () => {
    const xml = `<urlset>
      <url><loc>https://structuresinc.hiringthing.com/job/9279/heavy-civil-project-manager</loc></url>
      <url><loc>https://structuresinc.hiringthing.com/job/9279/project-manager</loc></url>
      <url><loc>https://structuresinc.hiringthing.com/</loc></url>
      <url><loc>https://Dealer.VeraHR-Hiring.com/job/77/sales</loc></url>
      <url><loc>http://insecure.hiringthing.com/job/5/x</loc></url>
    </urlset>`;
    expect(readHiringThingSitemap(xml)).toEqual(['https://structuresinc.hiringthing.com/job/9279/heavy-civil-project-manager', 'https://dealer.verahr-hiring.com/job/77/sales']);
  });

  it("maps a job page under the employer its posting names", () => {
    const url = 'https://structuresinc.hiringthing.com/job/14955/crane-operator';
    const job = readHiringThingJobPage(url, posting(), null, Date.parse('2026-10-10'));
    expect(job).toMatchObject({ title: 'Crane Operator', company: 'Structures, Inc.', location: 'Cayce, SC, US', sourceUrl: url, type: 'Full-time' });
    expect(job?.tags).toEqual(['Employer site', 'HiringThing']);
  });

  it('leaves out pages marked noindex, pages without a posting, and postings that name no employer', () => {
    const url = 'https://structuresinc.hiringthing.com/job/14955/crane-operator';
    const now = Date.parse('2026-10-10');
    expect(readHiringThingJobPage(url, posting('Structures, Inc.', '<meta name="robots" content="noindex">'), null, now)).toBeNull();
    expect(readHiringThingJobPage(url, posting(), 'noindex', now)).toBeNull();
    expect(readHiringThingJobPage(url, '<html><body>This job is closed</body></html>', null, now)).toBeNull();
    expect(readHiringThingJobPage(url, posting(''), null, now)).toBeNull();
  });
});

describe('HiringThing runs', () => {
  const sitemap = 'https://s3.amazonaws.com/b/sitemaps/cid_1_sitemap.xml.gz';
  const jobA = 'https://structuresinc.hiringthing.com/job/1/crane-operator';
  const jobB = 'https://structuresinc.hiringthing.com/job/2/carpenter';
  const jobC = 'https://blocked.hiringthing.com/job/3/welder';
  let stateFile: string;

  beforeEach(() => {
    net.pages.clear();
    net.requested.length = 0;
    net.touched.length = 0;
    stateFile = path.join(mkdtempSync(path.join(tmpdir(), 'hiringthing-')), 'state.json');
    process.env.HIRINGTHING_STATE_FILE = stateFile;
    net.pages.set(HIRINGTHING_SITEMAP_INDEX, { status: 200, body: `<sitemapindex><sitemap><loc>${sitemap}</loc></sitemap></sitemapindex>` });
    net.pages.set(sitemap, { status: 200, body: gzipSync(`<urlset><url><loc>${jobA}</loc></url><url><loc>${jobB}</loc></url></urlset>`) });
    net.pages.set(jobA, { status: 200, body: posting() });
    net.pages.set(jobB, { status: 200, body: posting().replace('Crane Operator', 'Carpenter') });
  });

  it('reads new job pages, then marks them seen without reading them again until the sitemaps say they closed', async () => {
    const now = Date.parse('2026-10-10T12:00:00Z');
    const first = await fetchAllHiringThingJobs({ nowMs: now, pageDelayMs: 0 });
    expect(first.map((job) => job.source_url).sort()).toEqual([jobA, jobB]);
    expect((first[0] as unknown as { company: string }).company).toBe('Structures, Inc.');

    net.requested.length = 0;
    const second = await fetchAllHiringThingJobs({ nowMs: now + 60 * 60 * 1000, pageDelayMs: 0 });
    expect(second).toEqual([]);
    expect(net.requested).toEqual([]);
    expect(net.touched).toHaveLength(2);

    // A day later the sitemaps are read again; job B has gone from them, so it's forgotten.
    net.pages.set(sitemap, { status: 200, body: gzipSync(`<urlset><url><loc>${jobA}</loc></url></urlset>`) });
    await fetchAllHiringThingJobs({ nowMs: now + 25 * 60 * 60 * 1000, pageDelayMs: 0 });
    const state = JSON.parse(readFileSync(stateFile, 'utf8'));
    expect(Object.keys(state.pages)).toEqual([jobA]);
  });

  it('stops at a 403 and leaves that site alone for a week, reading the others meanwhile', async () => {
    net.pages.set(sitemap, { status: 200, body: gzipSync(`<urlset><url><loc>${jobC}</loc></url><url><loc>${jobA}</loc></url></urlset>`) });
    net.pages.set(jobC, { status: 403, body: '' });
    const now = Date.parse('2026-10-10T12:00:00Z');
    const first = await fetchAllHiringThingJobs({ nowMs: now, pageDelayMs: 0 });
    let state = JSON.parse(readFileSync(stateFile, 'utf8'));
    expect(state.refused).toEqual({ 'blocked.hiringthing.com': now });
    expect(state.pages[jobC]).toBeUndefined();

    // Job A is read in the first run (by the other worker) or the next one; the refused site isn't asked again.
    net.requested.length = 0;
    const next = await fetchAllHiringThingJobs({ nowMs: now + 60 * 60 * 1000, pageDelayMs: 0 });
    expect([...first, ...next].map((job) => job.source_url)).toEqual([jobA]);
    expect(net.requested).not.toContain(jobC);
    state = JSON.parse(readFileSync(stateFile, 'utf8'));
    expect(state.pages[jobA]).toMatchObject({ open: true });
  });
});
