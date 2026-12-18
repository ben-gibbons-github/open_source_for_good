import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchTeamtailorBoard } from './TeamtailorAPI.js';

const item = (n: number) => ({ title: `Job ${n}`, url: `https://acme-tt.teamtailor.com/jobs/${n}`, date_published: '2026-10-01', content_html: '<p>Hi</p>' });

describe('Teamtailor feeds', () => {
  afterEach(() => vi.unstubAllGlobals());

  it("follows the feed's next_url past its first 100 jobs, on the board's own host only", async () => {
    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS = '0';
    const run = Date.now();
    const base = `https://acme-tt${run}.teamtailor.com/jobs.json`;
    const pages: Record<string, unknown> = {
      [base]: { title: 'Acme', items: [item(1), item(2)], next_url: `${base}?page=2&per_page=100` },
      [`${base}?page=2&per_page=100`]: { title: 'Acme', items: [item(3)], next_url: 'https://elsewhere.example/jobs.json?page=3' },
    };
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input instanceof Request ? input.url : input);
      if (url.endsWith('/robots.txt')) return new Response('', { status: 404 });
      const body = pages[url];
      return body ? new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } }) : new Response('{}', { status: 404 });
    });
    vi.stubGlobal('fetch', fetchMock);
    const jobs = await fetchTeamtailorBoard(`acme-tt${run}`, 'Acme Corp');
    expect(jobs.map((job) => job.title)).toEqual(['Job 1', 'Job 2', 'Job 3']);
    expect(jobs[0].company).toBe('Acme Corp');
    expect(fetchMock.mock.calls.map(([input]) => String(input instanceof Request ? input.url : input)).filter((url) => url.includes('elsewhere'))).toEqual([]);
  });
});
