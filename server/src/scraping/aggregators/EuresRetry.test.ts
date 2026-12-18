import { mkdtempSync, readFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';

const originalEnv = { ...process.env };

afterEach(() => {
  process.env = { ...originalEnv };
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const page = (ids: string[]) => JSON.stringify({
  numberRecords: ids.length,
  jvs: ids.map((id) => ({ id, title: `Welder ${id}`, employer: { name: 'Acme Metal' }, locationMap: { mt: ['MT00'] }, creationDate: Date.now() })),
  facets: { POSITION_LOCATION: { facetEntriesList: [{ code: 'mt', count: ids.length }, { code: 'cy', count: ids.length }] } },
});

describe('EURES request failures (2026-10-06)', () => {
  it('asks a failed request again, and leaves a country with a request that still fails unfinished', async () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'eures-'));
    process.env.EURES_PROGRESS_FILE = path.join(dir, 'progress.json');
    process.env.EURES_COUNTRIES = 'mt';
    process.env.EURES_RETRY_PAUSE_MS = '0';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    let calls = 0;
    let failFor = 1;   // the country's first request fails this many times
    let failing = '"mt"';
    vi.stubGlobal('fetch', vi.fn(async (input: string, init?: { body?: string }) => {
      const body = String(init?.body ?? '');
      if (String(input).endsWith('/robots.txt')) return new Response('', { status: 404 });
      calls += 1;
      if (body.includes(failing) && failFor > 0) {
        failFor -= 1;
        throw new TypeError('fetch failed');
      }
      return new Response(page([`a${calls}`, `b${calls}`]), { status: 200 });
    }));
    // The progress file's path is read when the module loads.
    const scrape = async (name: string) => {
      vi.resetModules();
      const { fetchAllEuresJobs } = await import('./EuresAPI.js');
      const { runWithScrapeRunContext: run } = await import('../core/ScrapeRunContext.js');
      return run({ componentName: name, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null }, () => fetchAllEuresJobs());
    };
    const jobs = await scrape(`EuresRetryTest${Date.now()}`);
    expect(jobs.length).toBeGreaterThan(0);
    expect(JSON.parse(readFileSync(process.env.EURES_PROGRESS_FILE, 'utf8')).mt ?? JSON.parse(readFileSync(process.env.EURES_PROGRESS_FILE, 'utf8')).finished?.mt).toBeTruthy();

    // Every attempt fails (another country, so no page of it is cached): it isn't marked finished.
    process.env.EURES_PROGRESS_FILE = path.join(dir, 'progress2.json');
    process.env.EURES_COUNTRIES = 'cy';
    failing = '"cy"';
    failFor = 99;
    await scrape(`EuresRetryTest2${Date.now()}`);
    const progress = existsSync(process.env.EURES_PROGRESS_FILE) ? JSON.parse(readFileSync(process.env.EURES_PROGRESS_FILE, 'utf8')) : {};
    expect(progress.cy ?? progress.finished?.cy).toBeFalsy();
  });

  it('keeps only the URLs when the run saves as it goes: every job is handed back, the result is their count', async () => {
    const dir = mkdtempSync(path.join(tmpdir(), 'eures-'));
    process.env.EURES_PROGRESS_FILE = path.join(dir, 'progress.json');
    process.env.EURES_COUNTRIES = 'mt';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    vi.stubGlobal('fetch', vi.fn(async (input: string) => {
      if (String(input).endsWith('/robots.txt')) return new Response('', { status: 404 });
      return new Response(page(['s1', 's2', 's3']), { status: 200 });
    }));
    vi.resetModules();
    const { fetchAllEuresJobs } = await import('./EuresAPI.js');
    const { runWithScrapeRunContext: run, isStreamedJobs, scrapedJobCount } = await import('../core/ScrapeRunContext.js');
    const handedBack = new Set<string>();
    const result = await run({
      componentName: `EuresStreamTest${Date.now()}`, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: null, streaming: true,
      onPartialJobs: (jobs) => { for (const job of jobs) handedBack.add(job.source_url); },
    }, () => fetchAllEuresJobs());
    expect(isStreamedJobs(result)).toBe(true);
    expect(handedBack.size).toBeGreaterThan(0);
    expect(scrapedJobCount(result)).toBe(handedBack.size);
  });
});

