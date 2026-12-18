import { mkdtempSync, readFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const net = vi.hoisted(() => ({ pages: new Map<string, { status: number; body: string }>(), requested: [] as string[], touched: [] as string[], deadlineAfter: Infinity }));

vi.mock('../core/httpCache/ScraperHttpCache.js', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../core/httpCache/ScraperHttpCache.js')>();
  const { RateLimitedScrapeError } = await import('../core/httpCache/ScraperHttpErrors.js');
  return {
    ...actual,
    scraperFetch: async (url: string) => {
      net.requested.push(url);
      const page = net.pages.get(url);
      if (page?.status === 403) throw new RateLimitedScrapeError(403, url, 'GET');
      return new Response(page?.body ?? 'Unknown subdomain.', { status: page?.status ?? 404 });
    },
  };
});
vi.mock('../db/ScrapedJobsDb.js', () => ({ touchScrapedJobKeys: (_component: string, keys: string[]) => { net.touched.push(...keys); } }));
vi.mock('../core/ScrapeRunContext.js', () => ({
  emitPartialScrapedJobs: async () => undefined,
  getScrapeHttpCacheSettings: () => null,
  isScrapeDeadlineReached: () => net.requested.length >= net.deadlineAfter,
  reportScrapeIncomplete: () => undefined,
}));
vi.mock('../core/PortalIngestionUtils.js', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../core/PortalIngestionUtils.js')>();
  return { ...actual, normalizeJobsWithCoordinates: async (_source: string, jobs: Array<{ sourceUrl: string; company: string; title: string }>) => jobs.map((job) => ({ source_url: job.sourceUrl, company: job.company, title: job.title })) };
});

const { fetchAllSoftgardenJobs, readSoftgardenJobPage, readSoftgardenSitemap, softgardenHosts } = await import('./SoftgardenAPI.js');

const posting = (organization = 'Kraftanlagen Gruppe', extra = '', title = 'Bauleiter (m/w/d)') => `<html><head>${extra}<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting",
  "title":"${title}","datePosted":"2026-10-01","employmentType":"FULL_TIME","hiringOrganization":{"@type":"Organization","name":"${organization}"},
  "jobLocation":{"@type":"Place","address":{"addressLocality":"München","addressRegion":"Bayern","addressCountry":"DE"}},
  "description":"<p>Sie leiten Baustellen.</p>"}</script></head><body></body></html>`;

describe('Softgarden sites, sitemaps and job pages', () => {
  it('reads site lines as hosts, each once', () => {
    expect(softgardenHosts(['kraftanlagen', 'Kraftanlagen.softgarden.io', 'https://agaplesion-jobs.softgarden.io/de/vacancies', 'hoeffner|Höffner', 'bad host!'])).toEqual([
      'kraftanlagen.softgarden.io', 'agaplesion-jobs.softgarden.io', 'hoeffner.softgarden.io',
    ]);
  });

  it("keeps the site's own job pages, each job once by id", () => {
    const xml = `<urlset>
      <url><loc>https://kraftanlagen.softgarden.io/de/vacancies</loc></url>
      <url><loc>https://kraftanlagen.softgarden.io/job/67986432/Bauleiter-m-w-d-</loc></url>
      <url><loc>https://kraftanlagen.softgarden.io/job/67986432/Bauleiter-m-w-d-?l=en</loc></url>
      <url><loc>https://kraftanlagen.softgarden.io/job/67230045/Schweißer-m-w-d-</loc></url>
      <url><loc>https://other.softgarden.io/job/5/x</loc></url>
      <url><loc>https://kraftanlagen.softgarden.io/de/imprint</loc></url>
    </urlset>`;
    expect(readSoftgardenSitemap(xml, 'kraftanlagen.softgarden.io')).toEqual([
      'https://kraftanlagen.softgarden.io/job/67986432/Bauleiter-m-w-d-',
      'https://kraftanlagen.softgarden.io/job/67230045/Schwei%C3%9Fer-m-w-d-',
    ]);
  });

  it('maps a job page under the employer its posting names', () => {
    const url = 'https://kraftanlagen.softgarden.io/job/67986432/Bauleiter-m-w-d-';
    const job = readSoftgardenJobPage(url, posting(), null, Date.parse('2026-10-10'));
    expect(job).toMatchObject({ title: 'Bauleiter (m/w/d)', company: 'Kraftanlagen Gruppe', location: 'München, Bayern, DE', sourceUrl: url, type: 'Full-time' });
    expect(job?.tags).toEqual(['Employer site', 'Softgarden']);
  });

  it('gives no posting date: the pages give the time of reading', () => {
    const url = 'https://kraftanlagen.softgarden.io/job/43560189/Betriebspraktikum-';
    const page = posting().replace('"datePosted":"2026-10-01"', '"datePosted":"2026-10-10T15:19:56.281+02:00","validThrough":"2028-10-10T15:19:56.281+02:00"');
    const job = readSoftgardenJobPage(url, page, null, Date.parse('2026-10-10T13:20:00Z'));
    expect(job?.title).toBe('Bauleiter (m/w/d)');
    expect(job?.posted).toBeUndefined();
  });

  it('leaves out pages marked noindex, pages without a posting, postings that name no employer, and unsolicited applications', () => {
    const url = 'https://kraftanlagen.softgarden.io/job/1/x';
    const now = Date.parse('2026-10-10');
    expect(readSoftgardenJobPage(url, posting('Kraftanlagen Gruppe', '<meta name="robots" content="noindex">'), null, now)).toBeNull();
    expect(readSoftgardenJobPage(url, posting(), 'noindex', now)).toBeNull();
    expect(readSoftgardenJobPage(url, '<html><body>Diese Stelle ist nicht mehr verfügbar</body></html>', null, now)).toBeNull();
    expect(readSoftgardenJobPage(url, posting(''), null, now)).toBeNull();
    expect(readSoftgardenJobPage(url, posting('Kraftanlagen Gruppe', '', 'Initiativbewerbung'), null, now)).toBeNull();
  });
});

describe('Softgarden runs', () => {
  const siteA = 'kraftanlagen.softgarden.io';
  const siteB = 'blocked.softgarden.io';
  const gone = 'gone.softgarden.io';
  const jobA = `https://${siteA}/job/1/Bauleiter-m-w-d-`;
  const jobB = `https://${siteA}/job/2/Monteur-m-w-d-`;
  const jobC = `https://${siteB}/job/3/Schweisser-m-w-d-`;
  let stateFile: string;

  beforeEach(() => {
    net.pages.clear();
    net.requested.length = 0;
    net.touched.length = 0;
    net.deadlineAfter = Infinity;
    stateFile = path.join(mkdtempSync(path.join(tmpdir(), 'softgarden-')), 'state.json');
    process.env.SOFTGARDEN_STATE_FILE = stateFile;
    net.pages.set(`https://${siteA}/sitemap.xml`, { status: 200, body: `<urlset><url><loc>${jobA}</loc></url><url><loc>${jobB}</loc></url></urlset>` });
    net.pages.set(jobA, { status: 200, body: posting() });
    net.pages.set(jobB, { status: 200, body: posting('Kraftanlagen Gruppe', '', 'Monteur (m/w/d)') });
  });

  it('reads new job pages, then marks them seen without reading them again until the sitemap says they closed', async () => {
    const now = Date.parse('2026-10-10T12:00:00Z');
    const hosts = [siteA, gone];
    const first = await fetchAllSoftgardenJobs({ nowMs: now, hosts, pageDelayMs: 0 });
    expect(first.map((job) => job.source_url).sort()).toEqual([jobA, jobB]);
    expect((first[0] as unknown as { company: string }).company).toBe('Kraftanlagen Gruppe');
    // The site that's gone lists nothing, and doesn't make every run read the sitemaps again.
    expect(JSON.parse(readFileSync(stateFile, 'utf8')).sitemaps[gone]).toEqual([]);

    net.requested.length = 0;
    const second = await fetchAllSoftgardenJobs({ nowMs: now + 60 * 60 * 1000, hosts, pageDelayMs: 0 });
    expect(second).toEqual([]);
    expect(net.requested).toEqual([]);
    expect(net.touched).toHaveLength(2);

    // A day later the sitemaps are read again; job B has gone from them, so it's forgotten.
    net.pages.set(`https://${siteA}/sitemap.xml`, { status: 200, body: `<urlset><url><loc>${jobA}</loc></url></urlset>` });
    await fetchAllSoftgardenJobs({ nowMs: now + 25 * 60 * 60 * 1000, hosts, pageDelayMs: 0 });
    expect(Object.keys(JSON.parse(readFileSync(stateFile, 'utf8')).pages)).toEqual([jobA]);
  });

  it('resumes a sitemap pass cut short where it stopped, and reads each sitemap once a day', async () => {
    const now = Date.parse('2026-10-10T12:00:00Z');
    const hosts = ['a.softgarden.io', 'b.softgarden.io', 'c.softgarden.io', siteA];
    net.deadlineAfter = 2;
    await fetchAllSoftgardenJobs({ nowMs: now, hosts, pageDelayMs: 0 });
    const firstRead = net.requested.filter((url) => url.endsWith('/sitemap.xml'));
    expect(firstRead).toHaveLength(2);
    expect(Object.keys(JSON.parse(readFileSync(stateFile, 'utf8')).sitemapReadAt).sort()).toEqual(firstRead.map((url) => new URL(url).host).sort());

    net.requested.length = 0;
    net.deadlineAfter = Infinity;
    await fetchAllSoftgardenJobs({ nowMs: now + 60 * 60 * 1000, hosts, pageDelayMs: 0 });
    const secondRead = net.requested.filter((url) => url.endsWith('/sitemap.xml'));
    expect([...firstRead, ...secondRead].sort()).toEqual(hosts.map((host) => `https://${host}/sitemap.xml`).sort());

    net.requested.length = 0;
    await fetchAllSoftgardenJobs({ nowMs: now + 2 * 60 * 60 * 1000, hosts, pageDelayMs: 0 });
    expect(net.requested.filter((url) => url.endsWith('/sitemap.xml'))).toEqual([]);
  });

  it('reads a site added to the list at the next run, not the next refresh', async () => {
    const now = Date.parse('2026-10-10T12:00:00Z');
    await fetchAllSoftgardenJobs({ nowMs: now, hosts: [gone], pageDelayMs: 0 });
    const next = await fetchAllSoftgardenJobs({ nowMs: now + 60 * 60 * 1000, hosts: [gone, siteA], pageDelayMs: 0 });
    expect(next.map((job) => job.source_url).sort()).toEqual([jobA, jobB]);
  });

  it('stops at a 403 and leaves that site alone for a week, reading the others meanwhile', async () => {
    net.pages.set(`https://${siteB}/sitemap.xml`, { status: 200, body: `<urlset><url><loc>${jobC}</loc></url></urlset>` });
    net.pages.set(jobC, { status: 403, body: '' });
    const now = Date.parse('2026-10-10T12:00:00Z');
    const hosts = [siteB, siteA];
    const first = await fetchAllSoftgardenJobs({ nowMs: now, hosts, pageDelayMs: 0 });
    let state = JSON.parse(readFileSync(stateFile, 'utf8'));
    expect(state.refused).toEqual({ [siteB]: now });
    expect(state.pages[jobC]).toBeUndefined();

    // Site A's jobs are read in the first run (by the other worker) or the next one; the refused site isn't asked again.
    net.requested.length = 0;
    const next = await fetchAllSoftgardenJobs({ nowMs: now + 60 * 60 * 1000, hosts, pageDelayMs: 0 });
    expect([...first, ...next].map((job) => job.source_url).sort()).toEqual([jobA, jobB]);
    expect(net.requested).not.toContain(jobC);
    state = JSON.parse(readFileSync(stateFile, 'utf8'));
    expect(state.pages[jobA]).toMatchObject({ open: true });
  });
});
