import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  buildScrapeLoadDebugStats,
  recordPageJobCount,
  releaseScraperSourceUrls,
  resetScrapeDebugTelemetry,
  setScraperDatabaseSourceUrls,
} from './ScrapeDebugTelemetry.js';

describe('scrape debug telemetry', () => {
  it('tracks jobs found per page for a scraper source', () => {
    resetScrapeDebugTelemetry();
    recordPageJobCount({ sourceName: 'Terra', query: 'software engineer', page: 1, jobsFound: 24 });
    recordPageJobCount({ sourceName: 'Terra', query: 'software engineer', page: 2, jobsFound: 18 });

    const stats = buildScrapeLoadDebugStats([]);
    expect(stats.pageJobCounts).toEqual([
      {
        label: 'Terra',
        query: 'software engineer',
        page: 1,
        jobsFound: 24,
      },
      {
        label: 'Terra',
        query: 'software engineer',
        page: 2,
        jobsFound: 18,
      },
    ]);
  });

  afterEach(() => {
    delete process.env.LOG_SCRAPED_PAGE_COUNTS;
    vi.restoreAllMocks();
  });

  it('logs the projected database size from a running count of new URLs', () => {
    process.env.LOG_SCRAPED_PAGE_COUNTS = '1';
    const lines: string[] = [];
    vi.spyOn(console, 'log').mockImplementation((line: string) => { lines.push(line); });
    resetScrapeDebugTelemetry();
    setScraperDatabaseSourceUrls('Workday', ['a', 'b']);
    recordPageJobCount({ sourceName: 'Workday', page: 1, jobsFound: 3, sourceUrls: ['a', 'c', 'd'] });
    recordPageJobCount({ sourceName: 'Workday', page: 2, jobsFound: 3, sourceUrls: ['c', 'e', 'b'] });

    expect(lines[0]).toContain('databaseJobs=4 databaseJobsBeforeScrape=2 new=2 alreadyInDatabase=1 alreadyFetchedThisRun=0');
    expect(lines[1]).toContain('databaseJobs=5 databaseJobsBeforeScrape=2 new=1 alreadyInDatabase=1 alreadyFetchedThisRun=1');
  });

  it('stays linear when a source scrapes many pages', () => {
    process.env.LOG_SCRAPED_PAGE_COUNTS = '1';
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    resetScrapeDebugTelemetry();
    setScraperDatabaseSourceUrls('Big', []);
    const started = performance.now();
    for (let page = 0; page < 4_000; page += 1) {
      recordPageJobCount({ sourceName: 'Big', page, jobsFound: 50, sourceUrls: Array.from({ length: 50 }, (_, i) => `u${page}-${i}`) });
    }
    expect(performance.now() - started).toBeLessThan(2_000);
  });

  it('keeps the most recent pages\' counts without their URLs, and lets a finished source\'s URL sets go', () => {
    resetScrapeDebugTelemetry();
    for (let page = 1; page <= 50_000; page += 1) recordPageJobCount({ sourceName: 'Big', page, jobsFound: 1, sourceUrls: [`u${page}`] });
    const stats = buildScrapeLoadDebugStats([]);
    expect(stats.pageJobCounts.length).toBeLessThanOrEqual(40_000);
    expect(stats.pageJobCounts.at(-1)).toEqual({ label: 'Big', query: '', page: 50_000, jobsFound: 1 });

    // Stored URLs count as already in the database until the source is released.
    resetScrapeDebugTelemetry();
    setScraperDatabaseSourceUrls('Src', ['a', 'b']);
    recordPageJobCount({ sourceName: 'Src', page: 1, jobsFound: 2, sourceUrls: ['a', 'c'] });
    releaseScraperSourceUrls('Src');
    recordPageJobCount({ sourceName: 'Src', page: 2, jobsFound: 2, sourceUrls: ['a', 'b'] });
    const summary = buildScrapeLoadDebugStats([]).scraperSummaries?.find((entry) => entry.label === 'Src');
    expect(summary?.alreadyInDatabase).toBe(1);
    expect(summary?.newJobs).toBe(3);
  });
});

