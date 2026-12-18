import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllFranceTravailJobs } from './FranceTravailAPI.js';

const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('France Travail', () => {
  it('stops at the first refused token instead of asking again for every query (2026-10-06)', async () => {
    process.env.FRANCE_TRAVAIL_CLIENT_ID = 'test-id';
    process.env.FRANCE_TRAVAIL_CLIENT_SECRET = 'test-secret';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const urls: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      urls.push(String(input));
      return new Response(JSON.stringify({ error: 'invalid_client' }), { status: 400, statusText: 'Bad Request' });
    }));
    const jobs = await runWithScrapeRunContext({ componentName: `FranceTravailTest${Date.now()}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null },
      () => fetchAllFranceTravailJobs());
    expect(jobs).toEqual([]);
    expect(urls.filter((url) => url.includes('access_token'))).toHaveLength(1);
    expect(urls.filter((url) => !url.includes('access_token'))).toEqual([]);
  });
});
