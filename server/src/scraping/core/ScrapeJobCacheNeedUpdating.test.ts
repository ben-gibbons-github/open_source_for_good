import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ScrapedJob } from './ScrapedJob.js';
import { loadComponentJobs, mergeJobsForCache } from './ScrapeJobCacheNeedUpdating.js';
import { isComponentCacheFresh, markComponentFresh, readAnyCache, readComponentJobKeys, readFreshCache, writeScrapedJobs } from '../db/ScrapedJobsDb.js';
import { buildScrapedJobKey } from './JobKey.js';
import { emitPartialScrapedJobs, isStreamingScrape, reportScrapeIncomplete, streamedJobs } from './ScrapeRunContext.js';

vi.mock('../db/ScrapedJobsDb.js', () => ({
  DEFAULT_CACHE_TTL_MS: 7 * 24 * 60 * 60 * 1000,
  readAnyCache: vi.fn(),
  readFreshCache: vi.fn(),
  writeScrapedJobs: vi.fn(),
  isComponentCacheFresh: vi.fn(),
  markComponentFresh: vi.fn(),
  readComponentJobKeys: vi.fn(),
}));

const readAnyCacheMock = vi.mocked(readAnyCache);
const readFreshCacheMock = vi.mocked(readFreshCache);
const writeScrapedJobsMock = vi.mocked(writeScrapedJobs);
const isComponentCacheFreshMock = vi.mocked(isComponentCacheFresh);
const markComponentFreshMock = vi.mocked(markComponentFresh);
const readComponentJobKeysMock = vi.mocked(readComponentJobKeys);

function makeJob(sourceUrl: string, description: string): ScrapedJob {
  return {
    name: 'Software Engineer',
    company_name: 'Acme',
    location: 'Remote',
    remote: 'Remote',
    location_lon: 0,
    location_lat: 0,
    description,
    type: 'Full-time',
    source: 'ExampleSource',
    source_url: sourceUrl,
    posted: '2026-01-01',
    impact_number: 0,
    audit_number: 0,
    audit_text: '',
    tags: [],
  };
}

describe('mergeJobsForCache', () => {
  it('keeps union of scraped and cached jobs', () => {
    const scraped = [makeJob('https://example.com/jobs/new', 'fresh')];
    const cached = [makeJob('https://example.com/jobs/old', 'stale')];

    const merged = mergeJobsForCache(scraped, cached);
    expect(merged).toHaveLength(2);
    expect(new Set(merged.map((job) => job.source_url))).toEqual(
      new Set(['https://example.com/jobs/new', 'https://example.com/jobs/old']),
    );
  });

  it('prefers scraped job when both sides have same key', () => {
    const scraped = [makeJob('https://example.com/jobs/123', 'fresh description')];
    const cached = [makeJob('https://example.com/jobs/123', 'stale description')];

    const merged = mergeJobsForCache(scraped, cached);
    expect(merged).toHaveLength(1);
    expect(merged[0]?.description).toBe('fresh description');
  });

  it('replaces the malformed historical ImpactPool snapshot', () => {
    const scraped = [makeJob('https://www.impactpool.org/jobs/new', 'fresh')];
    const cached = [
      {
        ...makeJob('https://www.impactpool.org/jobs/old', 'stale'),
        company_name: 'ImpactPool',
      },
    ];

    expect(mergeJobsForCache(scraped, cached, 'ImpactPool')).toEqual(scraped);
  });

  it('replaces the malformed historical CharityJob snapshot', () => {
    const scraped = [makeJob('https://www.charityjob.co.uk/jobs/acme/new-role/123', 'fresh')];
    const cached = [
      {
        ...makeJob('https://www.charityjob.co.uk/jobs/acme/old-role/122', 'stale'),
        company_name: 'CharityJob',
      },
    ];

    expect(mergeJobsForCache(scraped, cached, 'CharityJob')).toEqual(scraped);
  });
});

describe('loadComponentJobs stale cache refresh', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('persists scraped jobs, marks the component fresh, and returns them merged with the cache', async () => {
    const scraped = [makeJob('https://example.com/jobs/fresh', 'fresh')];
    const cached = [makeJob('https://example.com/jobs/stale', 'stale')];

    readFreshCacheMock.mockResolvedValueOnce(null);
    readAnyCacheMock.mockResolvedValueOnce(cached);

    const component = {
      name: 'ExampleSource',
      scrapeJobs: vi.fn().mockResolvedValue(scraped),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true });

    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    const [componentName, writtenJobs, writeOptions] = writeScrapedJobsMock.mock.calls[0] ?? [];
    expect(componentName).toBe('ExampleSource');
    // Only jobs the scrape returned are marked seen; cached ones keep their last-seen time.
    expect(writtenJobs?.map((job) => job.source_url)).toEqual(['https://example.com/jobs/fresh']);
    expect(writeOptions).toEqual({ markFresh: true });

    expect(result.refreshedFromSource).toBe(true);
    expect(result.status).toBe('scraped');
    expect(new Set(result.jobs.map((job) => job.source_url))).toEqual(
      new Set(['https://example.com/jobs/fresh', 'https://example.com/jobs/stale']),
    );
  });

  it('bypasses a fresh cache when force refresh is requested', async () => {
    const scraped = [makeJob('https://example.com/jobs/fresh', 'fresh')];
    const cached = [makeJob('https://example.com/jobs/cached', 'cached')];

    readFreshCacheMock.mockResolvedValueOnce(cached);
    readAnyCacheMock.mockResolvedValueOnce(cached);

    const component = {
      name: 'ExampleSource',
      scrapeJobs: vi.fn().mockResolvedValue(scraped),
    };

    const result = await loadComponentJobs(component, {
      scrapingEnabled: true,
      forceRefreshFromSource: true,
    });

    expect(component.scrapeJobs).toHaveBeenCalledTimes(1);
    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    expect(result.refreshedFromSource).toBe(true);
    expect(new Set(result.jobs.map((job) => job.source_url))).toEqual(
      new Set(['https://example.com/jobs/fresh', 'https://example.com/jobs/cached']),
    );
  });

  it('keeps jobs emitted before a timeout instead of discarding the whole run', async () => {
    readFreshCacheMock.mockResolvedValueOnce(null);
    readAnyCacheMock.mockResolvedValueOnce(null);

    const partialJob = makeJob('https://example.com/jobs/partial', 'found before the cutoff');
    const component = {
      name: 'SlowSource',
      timeoutMs: 50,
      scrapeJobs: vi.fn(async () => {
        await emitPartialScrapedJobs([partialJob]);
        await new Promise((resolve) => setTimeout(resolve, 500));
        return [partialJob];
      }),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true });

    expect(result.jobs.map((job) => job.source_url)).toEqual(['https://example.com/jobs/partial']);
    expect(result.status).toBe('scraped-partial');
    expect(result.detail).toBe('timeout');
    const lastWrite = writeScrapedJobsMock.mock.calls.at(-1);
    expect(lastWrite?.[2]).toEqual({ markFresh: false });
  });

  it('does not mark the component fresh when the scraper reports an incomplete run', async () => {
    readFreshCacheMock.mockResolvedValueOnce(null);
    readAnyCacheMock.mockResolvedValueOnce(null);

    const component = {
      name: 'BudgetedSource',
      scrapeJobs: vi.fn(async () => {
        reportScrapeIncomplete('deadline after 10/20 boards');
        return [makeJob('https://example.com/jobs/1', 'first half')];
      }),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true });

    expect(result.status).toBe('scraped-partial');
    expect(result.detail).toBe('deadline after 10/20 boards');
    expect(writeScrapedJobsMock.mock.calls[0]?.[2]).toEqual({ markFresh: false });
  });

  it('reports a stale-cache fallback when the scrape returns nothing', async () => {
    const cached = [makeJob('https://example.com/jobs/old', 'cached')];
    readFreshCacheMock.mockResolvedValueOnce(null);
    readAnyCacheMock.mockResolvedValueOnce(cached);

    const component = { name: 'BrokenSource', scrapeJobs: vi.fn().mockResolvedValue([]) };
    const result = await loadComponentJobs(component, { scrapingEnabled: true });

    expect(result.jobs).toEqual(cached);
    expect(result.status).toBe('scrape-empty-used-stale-cache');
    expect(writeScrapedJobsMock).not.toHaveBeenCalled();
  });
});

// The database path (SEARCH_BACKEND=index, retainJobs: false) streams (2026-10-07): the runner keeps the keys of the jobs
// handed back, not the jobs, and a scraper may return streamedJobs() once it has handed every job back.
describe('loadComponentJobs into the database (streaming)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    isComponentCacheFreshMock.mockReturnValue(false);
  });

  const stored = makeJob('https://example.com/jobs/old', 'seen again');
  const fresh = makeJob('https://example.com/jobs/new', 'new');

  it('saves a streaming scraper\'s jobs as they are handed back, and a complete run only marks the component fresh', async () => {
    readComponentJobKeysMock.mockReturnValue([buildScrapedJobKey(stored)]);
    const component = {
      name: 'StreamingSource',
      scrapeJobs: vi.fn(async () => {
        expect(isStreamingScrape()).toBe(true);
        await emitPartialScrapedJobs([stored, fresh]);
        return streamedJobs(2);
      }),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true, retainJobs: false });

    expect(result.status).toBe('scraped');
    expect(result.newJobsCount).toBe(1);
    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    expect(writeScrapedJobsMock.mock.calls[0]?.[1]?.map((job) => job.source_url)).toEqual([stored.source_url, fresh.source_url]);
    expect(writeScrapedJobsMock.mock.calls[0]?.[2]).toEqual({ markFresh: false });
    expect(markComponentFreshMock).toHaveBeenCalledWith('StreamingSource');
  });

  it('doesn\'t mark a streaming run fresh when the scraper reports it incomplete', async () => {
    readComponentJobKeysMock.mockReturnValue([]);
    const component = {
      name: 'StreamingBudgeted',
      scrapeJobs: vi.fn(async () => {
        await emitPartialScrapedJobs([fresh]);
        reportScrapeIncomplete('deadline after 1/2 boards');
        return streamedJobs(1);
      }),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true, retainJobs: false });

    expect(result.status).toBe('scraped-partial');
    expect(result.detail).toBe('deadline after 1/2 boards');
    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    expect(markComponentFreshMock).not.toHaveBeenCalled();
  });

  it('saves what was handed back before a timeout, without keeping the jobs', async () => {
    readComponentJobKeysMock.mockReturnValue([]);
    const component = {
      name: 'StreamingSlow',
      timeoutMs: 50,
      scrapeJobs: vi.fn(async () => {
        await emitPartialScrapedJobs([fresh]);
        await new Promise((resolve) => setTimeout(resolve, 500));
        return streamedJobs(1);
      }),
    };

    const result = await loadComponentJobs(component, { scrapingEnabled: true, retainJobs: false });

    expect(result.status).toBe('scraped-partial');
    expect(result.detail).toBe('timeout');
    expect(result.newJobsCount).toBe(1);
    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    expect(writeScrapedJobsMock.mock.calls[0]?.[1]?.map((job) => job.source_url)).toEqual([fresh.source_url]);
    expect(writeScrapedJobsMock.mock.calls[0]?.[2]).toEqual({ markFresh: false });
    expect(markComponentFreshMock).not.toHaveBeenCalled();
  });

  it('still saves a scraper that returns its jobs, marking the component fresh with them', async () => {
    readComponentJobKeysMock.mockReturnValue([]);
    const component = { name: 'ListSource', scrapeJobs: vi.fn().mockResolvedValue([fresh]) };

    const result = await loadComponentJobs(component, { scrapingEnabled: true, retainJobs: false });

    expect(result.status).toBe('scraped');
    expect(writeScrapedJobsMock).toHaveBeenCalledTimes(1);
    expect(writeScrapedJobsMock.mock.calls[0]?.[2]).toEqual({ markFresh: true });
    expect(markComponentFreshMock).not.toHaveBeenCalled();
  });

  it('saves a batch at once when 20,000 jobs wait, without waiting for the minute', async () => {
    readComponentJobKeysMock.mockReturnValue([]);
    const many = Array.from({ length: 20_000 }, (_, index) => makeJob(`https://example.com/jobs/${index}`, 'x'));
    let savedBeforeReturn = 0;
    const component = {
      name: 'StreamingBurst',
      scrapeJobs: vi.fn(async () => {
        await emitPartialScrapedJobs(many);
        savedBeforeReturn = writeScrapedJobsMock.mock.calls.length;
        return streamedJobs(many.length);
      }),
    };

    await loadComponentJobs(component, { scrapingEnabled: true, retainJobs: false });

    expect(savedBeforeReturn).toBe(1);
    expect(writeScrapedJobsMock.mock.calls[0]?.[1]).toHaveLength(20_000);
  });
});

