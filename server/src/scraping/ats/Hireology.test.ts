import { afterEach, describe, expect, it, vi } from 'vitest';
import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { extractJobPosting, fetchAllHireologyJobs, mapHireologyPosting, parseSitemapEntries } from './HireologyAPI.js';

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  deleteScraperHttpCacheRows({ source: `HireologyTest${runId}` });
});

const day = (offset: number) => new Date(Date.now() + offset * 86_400_000).toISOString();
const posting = (overrides: Record<string, unknown> = {}) => ({
  '@type': 'JobPosting', title: 'Caregiver PRN', datePosted: day(-3).slice(0, 10), validThrough: day(27),
  employmentType: 'PART_TIME', description: '<p>Care for residents. $18 - $22 per hour</p>',
  hiringOrganization: { '@type': 'Organization', name: 'Copper Creek Senior Living' },
  jobLocation: [{ '@type': 'Place', address: { addressLocality: 'South Jordan', addressRegion: 'UT', addressCountry: 'US' } }],
  ...overrides,
});
const page = (data: unknown) => `<html><script type="application/ld+json">${JSON.stringify(data)}</script></html>`;

describe('Hireology', () => {
  it('reads sitemap entries', () => {
    const xml = `<sitemapindex><sitemap><loc>https://careers.hireology.com/sitemaps/sitemap-1.xml</loc><lastmod>2026-09-27T01:05:50+00:00</lastmod></sitemap></sitemapindex>
      <urlset><url><loc>https://careers.hireology.com/acme/2887787/description</loc><lastmod>2026-09-27T04:26:38+00:00</lastmod></url></urlset>`;
    expect(parseSitemapEntries(xml)).toEqual([
      { loc: 'https://careers.hireology.com/sitemaps/sitemap-1.xml', lastmod: '2026-09-27T01:05:50+00:00' },
      { loc: 'https://careers.hireology.com/acme/2887787/description', lastmod: '2026-09-27T04:26:38+00:00' },
    ]);
  });

  it('finds the JobPosting in a list, a single object or a graph', () => {
    expect(extractJobPosting(page([{ '@type': 'WebSite' }, posting()]))?.title).toBe('Caregiver PRN');
    expect(extractJobPosting(page(posting({ title: 'Porter' })))?.title).toBe('Porter');
    expect(extractJobPosting(page({ '@graph': [{ '@type': 'Organization' }, posting({ title: 'Lot Attendant' })] }))?.title).toBe('Lot Attendant');
    expect(extractJobPosting('<html>no data</html>')).toBeNull();
  });

  it('maps a posting and drops expired ones', () => {
    const url = 'https://careers.hireology.com/coppercreekseniorliving/2873785/description';
    expect(mapHireologyPosting(url, posting())).toMatchObject({
      title: 'Caregiver PRN', company: 'Copper Creek Senior Living', location: 'South Jordan, UT, US', type: 'Part-time', sourceUrl: url, tags: ['Hireology'],
    });
    expect(mapHireologyPosting(url, posting({ jobLocationType: 'TELECOMMUTE', jobLocation: [] }))).toMatchObject({ remote: 'Remote', location: 'Remote' });
    expect(mapHireologyPosting(url, posting({ validThrough: day(-5) }))).toBeNull();
    expect(mapHireologyPosting(url, null)).toBeNull();
  });

  it('reads only recently changed job pages of recently changed companies', async () => {
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    process.env.HIREOLOGY_SITEMAP_URL = `https://careers.hireology.com/sitemap.xml?test=${runId}`;
    process.env.HIREOLOGY_PAGE_DELAY_MS = '0';
    const base = `https://careers.hireology.com/acme${runId}`;
    const requested: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      requested.push(String(input));
      if (input.includes('/sitemap.xml')) {
        return new Response(`<sitemapindex>
          <sitemap><loc>https://careers.hireology.com/sitemaps/fresh-${runId}.xml</loc><lastmod>${day(-1)}</lastmod></sitemap>
          <sitemap><loc>https://careers.hireology.com/sitemaps/stale-${runId}.xml</loc><lastmod>${day(-200)}</lastmod></sitemap>
        </sitemapindex>`, { status: 200 });
      }
      if (input.includes(`fresh-${runId}`)) {
        return new Response(`<urlset><url><loc>${base}</loc><lastmod>${day(-1)}</lastmod></url>
          <url><loc>${base}/1/description</loc><lastmod>${day(-1)}</lastmod></url>
          <url><loc>${base}/2/description</loc><lastmod>${day(-90)}</lastmod></url></urlset>`, { status: 200 });
      }
      if (input === `${base}/1/description`) return new Response(page([posting()]), { status: 200 });
      return new Response('not found', { status: 404 });
    }));

    const jobs = await runWithScrapeRunContext({ componentName: `HireologyTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllHireologyJobs());
    expect(jobs.map((job) => job.source_url)).toEqual([`${base}/1/description`]);
    expect(requested.some((url) => url.includes('stale-') || url.endsWith('/2/description'))).toBe(false);
  });
});
