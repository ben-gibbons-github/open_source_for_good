import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllWorkableSearchJobs } from './WorkableSearchAPI.js';

const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const job = (id: number) => ({ title: `Barista ${id}`, url: `https://apply.workable.com/acme/j/${id}`, company: { title: 'Acme Coffee' }, locations: ['Leeds, England'] });

describe('WorkableSearch', () => {
  it('asks a page that timed out again before ending the run (2026-10-06)', async () => {
    process.env.WORKABLE_SEARCH_RETRY_PAUSE_MS = '0';
    // Not from the HTTP cache: an earlier run of this test stored both pages, and the stub below was never asked.
    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS = '0';
    process.env.WORKABLE_SEARCH_LOCATIONS = 'Germany';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    let secondPageTries = 0;
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = String(input);
      // The robots check asks first (unless this host's answer is cached): it allows everything.
      if (url.endsWith('/robots.txt')) return new Response('User-agent: *\nAllow: /', { status: 200 });
      if (!url.includes('pageToken')) {
        return new Response(JSON.stringify({ totalSize: 2, nextPageToken: `t${Date.now()}`, jobs: [job(1)] }), { status: 200 });
      }
      secondPageTries += 1;
      if (secondPageTries === 1) throw new DOMException('The operation was aborted due to timeout', 'TimeoutError');
      return new Response(JSON.stringify({ totalSize: 2, jobs: [job(2)] }), { status: 200 });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `WorkableSearchTest${Date.now()}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null },
      () => fetchAllWorkableSearchJobs());
    expect(secondPageTries).toBe(2);
    expect(jobs.map((j) => j.name).sort()).toEqual(['Barista 1', 'Barista 2']);
  });

  it('walks one location at a time, keeps a job listed in two once, and goes on past a location that stops answering (2026-10-07)', async () => {
    process.env.WORKABLE_SEARCH_RETRY_PAUSE_MS = '0';
    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS = '0';
    process.env.WORKABLE_SEARCH_LOCATIONS = 'Germany|Nowhere|United States|California';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const asked: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = new URL(String(input));
      if (url.pathname === '/robots.txt') return new Response('User-agent: *\nAllow: /', { status: 200 });
      const location = url.searchParams.get('location') ?? '';
      asked.push(location);
      if (location === 'Nowhere') return new Response('upstream error', { status: 502 });
      if (location === 'Germany') return new Response(JSON.stringify({ totalSize: 1, jobs: [job(1)] }), { status: 200 });
      if (location === 'United States' && !url.searchParams.get('pageToken')) {
        return new Response(JSON.stringify({ totalSize: 3, nextPageToken: `us${Date.now()}`, jobs: [job(2)] }), { status: 200 });
      }
      if (location === 'United States') return new Response(JSON.stringify({ totalSize: 3, jobs: [job(3)] }), { status: 200 });
      return new Response(JSON.stringify({ totalSize: 2, jobs: [job(3), job(4)] }), { status: 200 });   // California repeats job 3
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `WorkableSearchSlices${Date.now()}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null },
      () => fetchAllWorkableSearchJobs());
    expect(new Set(asked)).toEqual(new Set(['Germany', 'Nowhere', 'United States', 'California']));
    expect(jobs.map((j) => j.name).sort()).toEqual(['Barista 1', 'Barista 2', 'Barista 3', 'Barista 4']);
  });
});
