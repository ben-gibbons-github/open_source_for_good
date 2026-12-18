import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { runWithScrapeRunContext } from '../core/ScrapeRunContext.js';
import { fetchAllEightfoldJobs } from './EightfoldAPI.js';

const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const WHOLE = '<p>Lockheed Martin Aeronautics is looking for a Staff Financial Strategist to lead enterprise and campaign strategy, '
  + 'building the long-range plans, briefing executives and working across programmes and functions.</p>';

describe('Eightfold', () => {
  it("fills a search result's missing description, and its pay, from the position details (2026-10-06)", async () => {
    const run = Date.now();
    process.env.ATS_DISCOVERY_DIR = mkdtempSync(path.join(tmpdir(), 'eightfold-'));
    process.env.EIGHTFOLD_SITES = `acme${run}|acme.com|Acme Aero`;
    process.env.EIGHTFOLD_PAGE_DELAY_MS = '0';
    process.env.EIGHTFOLD_REQUEST_DELAY_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    const details: string[] = [];
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      const url = String(input);
      if (url.includes('/api/pcsx/position_details')) {
        details.push(url);
        return new Response(JSON.stringify({ data: { id: 77, name: 'Staff Financial Strategist', locations: ['Fort Worth, TX'], department: 'Finance',
          jobDescription: WHOLE, efcustomTextCustpayrange: ['$100,000.00 - $150,000.00'] } }), { status: 200 });
      }
      if (url.includes('/api/pcsx/search')) {
        return new Response(JSON.stringify({ data: { count: 1, positions: [{ id: 77, name: 'Staff Financial Strategist', locations: ['Fort Worth, TX'], department: 'Finance' }] } }), { status: 200 });
      }
      return new Response('{}', { status: 200 });
    }));
    const [job] = await runWithScrapeRunContext({ componentName: `EightfoldTest${run}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null },
      () => fetchAllEightfoldJobs());
    expect(details).toHaveLength(1);
    expect(job.description).toContain('enterprise and campaign strategy');
    expect(job.description_source).toBe('job page');
    expect(job.source_url).toBe(`https://acme${run}.eightfold.ai/careers/job/77?domain=acme.com`);
    expect([job.salary_min, job.salary_max]).toEqual([100000, 150000]);
  });
});
