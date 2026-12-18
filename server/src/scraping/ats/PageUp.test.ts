import { afterEach, describe, expect, it, vi } from 'vitest';
import { deleteScraperHttpCacheRows } from '../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllPageUpJobs, mapPageUpPosting, pageUpCountry, pageUpEmployerName, pageUpHasMore, parsePageUpListing, parsePageUpSiteLine } from './PageUpAPI.js';

const posting = (id: string, title: string, place: string, closes = '') => `
  <tr>
    <td><a class="job-link" href="/873/cw/en-us/job/${id}/slug">${title}</a></td>
    <td><span class="location">${place}</span></td>
    <td class="closing-date">${closes ? `<span class="close-date"><time datetime="${closes}">Oct 10, 2026 </time></span>` : ''}</td>
  </tr>
  <tr class="summary">
    <td colspan="3">Summary of ${title}.</td>
  </tr>`;

const runId = `${Date.now()}${Math.random().toString(36).slice(2, 8)}`;
const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  deleteScraperHttpCacheRows({ source: `PageUpTest${runId}` });
});

describe('PageUp', () => {
  it('reads site lines, skipping internal portals', () => {
    expect(parsePageUpSiteLine('873/cw/en-us')).toEqual({ path: '873/cw/en-us' });
    expect(parsePageUpSiteLine('865/CW/en-us/|Lehigh University')).toEqual({ path: '865/cw/en-us', name: 'Lehigh University' });
    expect(parsePageUpSiteLine('949/ci/en')).toBeNull();
    expect(parsePageUpSiteLine('873/pouat/en-us')).toBeNull();
    expect(parsePageUpSiteLine('873/cwuat/en-us')).toBeNull();
    expect(parsePageUpSiteLine('careers')).toBeNull();
  });

  it('parses a listing page', () => {
    const html = `<img src="logo.png" alt="The California State University" />
      <table>${posting('562654', 'Citation Processing Coordinator', 'San Jos&#233;', '2026-10-11T06:55:00Z')}${posting('562339', 'Groundskeeper', 'Partial Remote, Fresno')}</table>
      <a class="more-link button" style="display:block" title="More Jobs" data-page="2">`;
    expect(parsePageUpListing(html)).toEqual([
      { id: '562654', path: '/873/cw/en-us/job/562654/slug', title: 'Citation Processing Coordinator', location: 'San José', closes: '2026-10-11T06:55:00Z', summary: 'Summary of Citation Processing Coordinator.' },
      { id: '562339', path: '/873/cw/en-us/job/562339/slug', title: 'Groundskeeper', location: 'Partial Remote, Fresno', summary: 'Summary of Groundskeeper.' },
    ]);
    expect(pageUpHasMore(html)).toBe(true);
    expect(pageUpHasMore('<a class="more-link button" style="display:none">')).toBe(false);
    expect(pageUpEmployerName(html)).toBe('The California State University');
    expect(pageUpEmployerName('<title>Careers at Lehigh - Recent Jobs</title>')).toBe('Lehigh');
  });

  it('keeps one copy of postings that several portals list', async () => {
    const clients = [700000 + (Date.now() % 90000), 800000 + (Date.now() % 90000)];
    process.env.PAGEUP_SITES = `${clients[0]}/cw/en,${clients[0]}/hiw/en,${clients[1]}/cw/en`;
    process.env.PAGEUP_CONCURRENCY = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async () =>
      // Every portal lists the first client's two postings.
      new Response(`<title>Linfox</title>${posting('1', 'Driver', 'Perth, WA')}${posting('2', 'Forklift Operator', 'Perth, WA')}`.replace(/\/873\/cw\/en-us\//g, `/${clients[0]}/cw/en/`),
        { status: 200, headers: { 'Content-Type': 'text/html' } })));

    const jobs = await runWithScrapeRunContext({ componentName: `PageUpTest${runId}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllPageUpJobs());
    expect(jobs.map((job) => job.name).sort()).toEqual(['Driver', 'Forklift Operator']);
  });

  it('maps a posting, naming the portal country for bare cities', () => {
    expect(pageUpCountry('873/cw/en-us')).toBe('United States');
    expect(pageUpCountry('949/cw/en')).toBe('');
    const [first, second] = parsePageUpListing(`${posting('1', 'Library Assistant - Casual', 'Fresno', '2026-10-11T06:55:00Z')}${posting('2', 'Registrar', 'Partial Remote, Fresno')}`);
    expect(mapPageUpPosting('CSU', first, 'United States')).toMatchObject({
      title: 'Library Assistant - Casual', company: 'CSU', location: 'Fresno, United States', type: 'Part-time', remote: 'Unknown',
      sourceUrl: 'https://careers.pageuppeople.com/873/cw/en-us/job/1/slug', description: 'Summary of Library Assistant - Casual.', meta: [['closing', '2026-10-11']],
    });
    expect(mapPageUpPosting('CSU', second, 'United States')).toMatchObject({ location: 'Partial Remote, Fresno', remote: 'Hybrid', meta: [] });
  });
});
