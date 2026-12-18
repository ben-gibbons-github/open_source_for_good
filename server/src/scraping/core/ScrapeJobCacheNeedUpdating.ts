import path from 'node:path';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

import { DEFAULT_CACHE_TTL_MS, isComponentCacheFresh, markComponentFresh, readAnyCache, readComponentJobKeys, readFreshCache, writeScrapedJobs } from '../db/ScrapedJobsDb.js';
import { buildScrapedJobKey } from './JobKey.js';
import { getJobStalenessPolicy, isStaleScrapedJob } from './JobStaleness.js';
import { isStreamedJobs, runWithScrapeRunContext } from './ScrapeRunContext.js';
import { getBlockedSource, getPausedSource } from './SourceCompliance.js';
import { recordScraperUrlTraversal, releaseScraperSourceUrls, runWithScraperSource, setScraperDatabaseSourceUrls, tagJobsWithLoadOrigin } from './ScrapeDebugTelemetry.js';
import { isSqlOnlyCacheLoadingEnabled } from '../../utils/SqlOnlyCacheLoading.js';
import type { ScrapedJob } from './ScrapedJob.js';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const CACHES_NEED_UPDATING_FILE = path.resolve(moduleDir, '../../../cache/cachesNeedUpdating.json');
export const DEFAULT_SCRAPER_TIMEOUT_MS = 300_000;
// Partial results are flushed to SQLite this often, so a restart mid-scrape keeps progress.
const PARTIAL_PERSIST_INTERVAL_MS = 60_000;
// ...and as soon as this many wait, so a burst of replayed pages (EURES: 100k+ jobs a minute) isn't held in memory.
const PARTIAL_PERSIST_MAX_JOBS = 20_000;
const LOG_NEW_SCRAPED_JOBS = process.env.LOG_NEW_SCRAPED_JOBS === '1'
  || process.env.LOG_NEW_SCRAPED_JOBS === 'true';

export interface ScraperComponent {
  name: string;
  scrapeJobs: (onPageJobs?: (jobs: ScrapedJob[]) => Promise<void>) => Promise<ScrapedJob[]>;
  /** How long a completed refresh stays fresh before the next startup re-scrapes. Default 7 days. */
  refreshIntervalMs?: number;
  /** How long this component's fetched pages stay in the HTTP cache. Defaults to refreshIntervalMs. */
  httpCacheTtlMs?: number;
  /** Wall-clock budget for one scrape. Default 5 minutes. */
  timeoutMs?: number;
  /** Components in the same lane (same host) run one at a time; different lanes run in parallel. */
  lane?: string;
  /** Set when the upstream blocks or removed its jobs: serve cached jobs (until they age out) without scraping. */
  disabledReason?: string;
}

export type ComponentLoadStatus =
  | 'fresh-cache'
  | 'scraped'
  | 'scraped-partial'
  | 'scrape-empty-used-stale-cache'
  | 'scrape-empty-no-cache'
  | 'scraping-disabled';

export interface LoadComponentJobsResult {
  jobs: ScrapedJob[];
  refreshedFromSource: boolean;
  newJobsCount: number;
  status?: ComponentLoadStatus;
  /** Why a scrape was partial or empty (timeout, deadline, rate limit...). */
  detail?: string;
}

interface LoadComponentJobsOptions {
  scrapingEnabled: boolean;
  forceRefreshFromSource?: boolean;
  onPageJobs?: (jobs: ScrapedJob[]) => Promise<void>;
  /**
   * false (SEARCH_BACKEND=index): scrape into the jobs DB (and search index) without loading or
   * returning the component's jobs; fresh components are skipped outright.
   */
  retainJobs?: boolean;
}

function normalizeJobKeyPart(value: unknown): string {
  return String(value ?? '').trim().toLowerCase();
}

function buildJobMergeKey(job: ScrapedJob): string {
  const sourceUrl = normalizeJobKeyPart(job.source_url);
  if (sourceUrl) {
    return `url:${sourceUrl}`;
  }

  // Fallback for sources that occasionally omit URLs.
  return [
    'fallback',
    normalizeJobKeyPart(job.source),
    normalizeJobKeyPart(job.name),
    normalizeJobKeyPart(job.company_name),
    normalizeJobKeyPart(job.location),
    normalizeJobKeyPart(job.posted),
  ].join('|');
}

export function mergeJobsForCache(
  scrapedJobs: ScrapedJob[],
  cachedJobs: ScrapedJob[],
  componentName = '',
): ScrapedJob[] {
  if (componentName === 'ImpactPool' || componentName === 'CharityJob') {
    return scrapedJobs;
  }

  const mergedByKey = new Map<string, ScrapedJob>();

  for (const job of cachedJobs) {
    mergedByKey.set(buildJobMergeKey(job), job);
  }

  for (const job of scrapedJobs) {
    // Freshly scraped values should overwrite stale entries for the same key.
    mergedByKey.set(buildJobMergeKey(job), job);
  }

  return Array.from(mergedByKey.values());
}

function getMergeBreakdown(scrapedJobs: ScrapedJob[], cachedJobs: ScrapedJob[]): {
  scrapedOnly: number;
  cacheOnly: number;
  overlap: number;
} {
  const scrapedKeys = new Set(scrapedJobs.map((job) => buildJobMergeKey(job)));
  const cachedKeys = new Set(cachedJobs.map((job) => buildJobMergeKey(job)));

  let overlap = 0;
  for (const key of scrapedKeys) {
    if (cachedKeys.has(key)) {
      overlap += 1;
    }
  }

  return {
    scrapedOnly: Math.max(0, scrapedKeys.size - overlap),
    cacheOnly: Math.max(0, cachedKeys.size - overlap),
    overlap,
  };
}

function logNewScrapedJobs(componentName: string, jobs: ScrapedJob[]): void {
  if (!LOG_NEW_SCRAPED_JOBS || jobs.length === 0) {
    return;
  }

  for (const job of jobs) {
    console.log(
      [
        `[NewScrapedJob] source=${componentName}`,
        `name=${JSON.stringify(String(job.name ?? ''))}`,
        `company=${JSON.stringify(String(job.company_name ?? ''))}`,
        `date=${JSON.stringify(String(job.posted ?? ''))}`,
        `description=${JSON.stringify(String(job.description ?? ''))}`,
      ].join(' '),
    );
  }
}

function uniqueNames(values: string[]): string[] {
  return Array.from(
    new Set(
      values
        .map((value) => String(value ?? '').trim())
        .filter(Boolean),
    ),
  );
}

function parseCachesNeedUpdatingPayload(payload: string): string[] {
  try {
    const parsed = JSON.parse(payload) as unknown;
    if (Array.isArray(parsed)) {
      return uniqueNames(parsed.map((value) => String(value ?? '')));
    }

    if (parsed && typeof parsed === 'object') {
      const sourceObject = parsed as { sources?: unknown; caches?: unknown; components?: unknown };
      const candidates = sourceObject.sources ?? sourceObject.caches ?? sourceObject.components;
      if (Array.isArray(candidates)) {
        return uniqueNames(candidates.map((value) => String(value ?? '')));
      }
    }
  } catch {
    return [];
  }

  return [];
}

export async function readCachesNeedUpdatingRequests(): Promise<string[]> {
  if (isSqlOnlyCacheLoadingEnabled()) {
    return [];
  }

  try {
    const raw = await readFile(CACHES_NEED_UPDATING_FILE, 'utf8');
    return parseCachesNeedUpdatingPayload(raw);
  } catch {
    await writeFile(CACHES_NEED_UPDATING_FILE, '[]\n', 'utf8');
    return [];
  }
}

export async function writeCachesNeedUpdatingRequests(names: string[]): Promise<void> {
  const unique = uniqueNames(names);
  await writeFile(CACHES_NEED_UPDATING_FILE, `${JSON.stringify(unique, null, 2)}\n`, 'utf8');
}

export function resolveCacheRefreshTargets(
  requestedUpdates: string[],
  components: ScraperComponent[],
): { refreshTargets: Set<string>; unknownTargets: string[] } {
  const knownComponentNames = new Set(components.map((component) => component.name));
  const refreshTargets = new Set(requestedUpdates.filter((name) => knownComponentNames.has(name)));
  const unknownTargets = requestedUpdates.filter((name) => !knownComponentNames.has(name));

  return {
    refreshTargets,
    unknownTargets,
  };
}

interface ScrapeAttempt {
  jobs: ScrapedJob[];
  /**
   * A streaming run's jobs were all saved as they were handed back: then `jobs` is empty and these are their keys
   * (a streamed result, or a timeout while streaming).
   */
  savedKeys?: Set<string>;
  timedOut: boolean;
  incompleteReason?: string;
}

async function scrapeWithTimeout(
  component: ScraperComponent,
  onPageJobs: ((jobs: ScrapedJob[]) => Promise<void>) | undefined,
  streaming = false,
): Promise<ScrapeAttempt> {
  const timeoutMs = component.timeoutMs ?? DEFAULT_SCRAPER_TIMEOUT_MS;
  const refreshIntervalMs = component.refreshIntervalMs ?? DEFAULT_CACHE_TTL_MS;
  // Streaming (the database path) keeps only the keys of the jobs handed back: the jobs themselves are saved as they come.
  // Otherwise the jobs are kept, for the in-memory pool if the scraper times out.
  const partialKeys = new Set<string>();
  const partialJobsByKey = streaming ? null : new Map<string, ScrapedJob>();
  let unpersistedJobs: ScrapedJob[] = [];
  let lastPersistAtMs = Date.now();
  let timeoutHandle: ReturnType<typeof setTimeout> | undefined;

  const persistPartialJobs = async (): Promise<void> => {
    if (unpersistedJobs.length === 0) return;
    const batch = unpersistedJobs;
    unpersistedJobs = [];
    lastPersistAtMs = Date.now();
    await writeScrapedJobs(component.name, batch, { markFresh: false });
  };

  const context = {
    componentName: component.name,
    deadlineMs: Date.now() + timeoutMs,
    // Pages age out with the component. Re-running a scraper sooner (a restart,
    // npm run dev, a forced refresh) replays them; only the TTL, refresh mode or a
    // purge (see ScraperHttpCachePolicy) sends it back to the network.
    httpCacheTtlMs: component.httpCacheTtlMs ?? refreshIntervalMs,
    incompleteReason: undefined as string | undefined,
    streaming,
    onPartialJobs: async (jobs: ScrapedJob[]) => {
      // A replay of cached pages can hand back hundreds of thousands of jobs at once;
      // push(...jobs) would overflow the call stack.
      for (const job of jobs) {
        const key = buildScrapedJobKey(job);
        if (partialJobsByKey) partialJobsByKey.set(key, job);
        else partialKeys.add(key);
        unpersistedJobs.push(job);
      }
      await onPageJobs?.(jobs);
      if (Date.now() - lastPersistAtMs >= PARTIAL_PERSIST_INTERVAL_MS || unpersistedJobs.length >= PARTIAL_PERSIST_MAX_JOBS) {
        await persistPartialJobs();
      }
    },
  };

  const timeoutPromise = new Promise<'timeout'>((resolve) => {
    timeoutHandle = setTimeout(() => resolve('timeout'), timeoutMs);
  });

  const scrapePromise = runWithScrapeRunContext(context, () =>
    runWithScraperSource(component.name, () => component.scrapeJobs(onPageJobs)),
  );

  const result = await Promise.race([scrapePromise, timeoutPromise]);
  if (timeoutHandle) {
    clearTimeout(timeoutHandle);
  }

  if (result === 'timeout') {
    // Keep whatever the scraper handed back before the deadline instead of discarding it: streaming, it's saved now as
    // its earlier batches were.
    if (!partialJobsByKey) {
      await persistPartialJobs();
      return { jobs: [], savedKeys: partialKeys, timedOut: true, incompleteReason: 'timeout' };
    }
    return { jobs: Array.from(partialJobsByKey.values()), timedOut: true, incompleteReason: 'timeout' };
  }
  if (isStreamedJobs(result)) {
    await persistPartialJobs();
    return { jobs: [], savedKeys: partialKeys, timedOut: false, incompleteReason: context.incompleteReason };
  }

  return { jobs: result, timedOut: false, incompleteReason: context.incompleteReason };
}

/** SEARCH_BACKEND=index: refreshes a stale component in the DB; the jobs stay out of memory. */
async function scrapeComponentIntoDatabase(
  component: ScraperComponent,
  options: LoadComponentJobsOptions,
): Promise<LoadComponentJobsResult> {
  const { forceRefreshFromSource = false, onPageJobs } = options;
  const scrapingEnabled = options.scrapingEnabled && !component.disabledReason;
  const refreshIntervalMs = component.refreshIntervalMs ?? DEFAULT_CACHE_TTL_MS;

  if (!forceRefreshFromSource && isComponentCacheFresh(component.name, refreshIntervalMs)) {
    console.log(`[Scraper] ${component.name}: stored jobs are fresh; not scraping.`);
    recordScraperUrlTraversal({ sourceName: component.name, plannedUrlCount: null, actualUrlCount: 0, stopReason: 'used-fresh-cache' });
    return { jobs: [], refreshedFromSource: false, newJobsCount: 0, status: 'fresh-cache' };
  }

  if (!scrapingEnabled) {
    recordScraperUrlTraversal({ sourceName: component.name, plannedUrlCount: null, actualUrlCount: 0, stopReason: 'scraping-disabled-used-cache' });
    return { jobs: [], refreshedFromSource: false, newJobsCount: 0, status: 'scraping-disabled', detail: component.disabledReason };
  }

  if (forceRefreshFromSource) {
    console.log(`Force refresh: bypassing cache and scraping ${component.name} from source`);
  }

  const existingKeys = new Set(readComponentJobKeys(component.name));
  setScraperDatabaseSourceUrls(
    component.name,
    Array.from(existingKeys, (key) => (key.startsWith('url:') ? key.slice(4) : '')).filter(Boolean),
    existingKeys.size,
  );

  const { jobs: scrapedJobs, savedKeys, timedOut, incompleteReason } = await scrapeWithTimeout(component, onPageJobs, true);
  releaseScraperSourceUrls(component.name);
  const scrapedCount = savedKeys ? savedKeys.size : scrapedJobs.length;
  if (timedOut) {
    console.warn(
      `[ScraperTimeout] ${component.name} exceeded ${Math.round((component.timeoutMs ?? DEFAULT_SCRAPER_TIMEOUT_MS) / 1000)}s; keeping ${scrapedCount} job(s) it returned before the cutoff.`,
    );
    recordScraperUrlTraversal({ sourceName: component.name, plannedUrlCount: null, actualUrlCount: 0, stopReason: 'scraper-timeout' });
  }

  if (scrapedCount === 0) {
    console.warn(`Scraper for ${component.name} returned 0 jobs.`);
    const hasStored = existingKeys.size > 0;
    recordScraperUrlTraversal({
      sourceName: component.name,
      plannedUrlCount: null,
      actualUrlCount: 0,
      stopReason: hasStored ? 'source-empty-used-stale-cache' : (timedOut ? 'scraper-timeout-no-cache' : 'source-empty-no-cache'),
    });
    return {
      jobs: [],
      refreshedFromSource: false,
      newJobsCount: 0,
      status: hasStored ? 'scrape-empty-used-stale-cache' : 'scrape-empty-no-cache',
      detail: timedOut ? 'timed out before returning any jobs' : (incompleteReason ?? 'returned 0 jobs'),
    };
  }

  const completed = !timedOut && !incompleteReason;
  let newJobsCount = 0;
  if (savedKeys) {
    // Every job was saved as it was handed back; only a complete run marks the component fresh.
    for (const key of savedKeys) if (!existingKeys.has(key)) newJobsCount += 1;
    if (completed) markComponentFresh(component.name);
  } else {
    const newJobs = scrapedJobs.filter((job) => !existingKeys.has(buildScrapedJobKey(job)));
    logNewScrapedJobs(component.name, newJobs);
    newJobsCount = newJobs.length;
    // Only a complete run marks the component fresh; a partial one resumes on the next startup.
    await writeScrapedJobs(component.name, scrapedJobs, { markFresh: completed });
  }
  console.log(
    `Scraped ${scrapedCount} jobs from ${component.name}${completed ? '' : ` (partial: ${incompleteReason})`} (${newJobsCount} new, ${existingKeys.size} stored before)`,
  );

  return {
    jobs: [],
    refreshedFromSource: true,
    newJobsCount,
    status: completed ? 'scraped' : 'scraped-partial',
    detail: completed ? undefined : incompleteReason,
  };
}

export async function loadComponentJobs(
  component: ScraperComponent,
  options: LoadComponentJobsOptions,
): Promise<LoadComponentJobsResult> {
  // Sources we may not use: nothing is scraped and stored jobs aren't loaded (SourcePurge deletes a
  // blocked source's jobs; a paused source's stay stored, out of search, until it's resumed).
  if (getBlockedSource(component.name) || getPausedSource(component.name)) {
    return { jobs: [], refreshedFromSource: false, newJobsCount: 0, status: 'scraping-disabled', detail: component.disabledReason };
  }
  if (options.retainJobs === false) {
    return scrapeComponentIntoDatabase(component, options);
  }
  const { forceRefreshFromSource = false, onPageJobs } = options;
  const scrapingEnabled = options.scrapingEnabled && !component.disabledReason;

  const refreshIntervalMs = component.refreshIntervalMs ?? DEFAULT_CACHE_TTL_MS;
  const freshCachedJobs = await readFreshCache(component.name, refreshIntervalMs);
  if (freshCachedJobs && !forceRefreshFromSource) {

    if (forceRefreshFromSource) {
      console.log(
        `Force refresh requested for ${component.name}, but a fresh cache exists (< 7 days). Using cached jobs instead of pulling from source.`,
      );
    } else {
      console.log(`Loaded ${freshCachedJobs.length} jobs from cache for ${component.name}`);
    }

    tagJobsWithLoadOrigin(freshCachedJobs, component.name, 'cache');
    recordScraperUrlTraversal({
      sourceName: component.name,
      plannedUrlCount: null,
      actualUrlCount: 0,
      stopReason: 'used-fresh-cache',
    });
    return {
      jobs: freshCachedJobs,
      refreshedFromSource: false,
      newJobsCount: 0,
      status: 'fresh-cache',
    };
  }

  if (freshCachedJobs && forceRefreshFromSource) {
    console.log(
      `Force refresh requested for ${component.name}; bypassing fresh cache and scraping source anyway.`,
    );
  }

  if (!scrapingEnabled) {
    if (forceRefreshFromSource) {
      console.warn(
        `Force refresh requested for ${component.name}, but scraping is disabled in current environment. Falling back to cache.`,
      );
    }

    const cachedJobs = await readAnyCache(component.name);
    if (cachedJobs) {

      console.log(
        `Scraping disabled for current environment. Loaded ${cachedJobs.length} cached jobs for ${component.name}`,
      );
      tagJobsWithLoadOrigin(cachedJobs, component.name, 'cache');
      recordScraperUrlTraversal({
        sourceName: component.name,
        plannedUrlCount: null,
        actualUrlCount: 0,
        stopReason: 'scraping-disabled-used-cache',
      });
      return {
        jobs: cachedJobs,
        refreshedFromSource: false,
        newJobsCount: 0,
        status: 'scraping-disabled',
        detail: component.disabledReason,
      };
    }

    console.warn(
      `Scraping disabled for current environment and no cache found for ${component.name}. Returning 0 jobs.`,
    );
    recordScraperUrlTraversal({
      sourceName: component.name,
      plannedUrlCount: null,
      actualUrlCount: 0,
      stopReason: 'scraping-disabled-no-cache',
    });
    return {
      jobs: [],
      refreshedFromSource: false,
      newJobsCount: 0,
      status: 'scraping-disabled',
      detail: component.disabledReason,
    };
  }

  if (forceRefreshFromSource) {
    console.log(`Force refresh: bypassing cache and scraping ${component.name} from source`);
  }

  const existingCachedJobs = await readAnyCache(component.name);
  setScraperDatabaseSourceUrls(
    component.name,
    (existingCachedJobs ?? []).map((job) => String(job.source_url ?? '').trim()).filter(Boolean),
    existingCachedJobs?.length ?? 0,
  );

  const { jobs: scrapedJobs, timedOut, incompleteReason } = await scrapeWithTimeout(component, onPageJobs);
  releaseScraperSourceUrls(component.name);
  if (timedOut) {
    console.warn(
      `[ScraperTimeout] ${component.name} exceeded ${Math.round((component.timeoutMs ?? DEFAULT_SCRAPER_TIMEOUT_MS) / 1000)}s; keeping ${scrapedJobs.length} job(s) it returned before the cutoff.`,
    );
    recordScraperUrlTraversal({
      sourceName: component.name,
      plannedUrlCount: null,
      actualUrlCount: 0,
      stopReason: 'scraper-timeout',
    });
  }

  if (scrapedJobs.length === 0) {
    console.warn(`Scraper for ${component.name} returned 0 jobs.`);

    const emptyDetail = timedOut ? 'timed out before returning any jobs' : (incompleteReason ?? 'returned 0 jobs');
    const staleCache = existingCachedJobs;
    if (staleCache) {

      console.warn(
        `Using stale cache for ${component.name} because fresh scrape returned 0 jobs (${staleCache.length} jobs)`,
      );
      tagJobsWithLoadOrigin(staleCache, component.name, 'cache');
      recordScraperUrlTraversal({
        sourceName: component.name,
        plannedUrlCount: null,
        actualUrlCount: 0,
        stopReason: 'source-empty-used-stale-cache',
      });
      return {
        jobs: staleCache,
        refreshedFromSource: false,
        newJobsCount: 0,
        status: 'scrape-empty-used-stale-cache',
        detail: emptyDetail,
      };
    }

    recordScraperUrlTraversal({
      sourceName: component.name,
      plannedUrlCount: null,
      actualUrlCount: 0,
      stopReason: timedOut ? 'scraper-timeout-no-cache' : 'source-empty-no-cache',
    });
    return {
      jobs: [],
      refreshedFromSource: false,
      newJobsCount: 0,
      status: 'scrape-empty-no-cache',
      detail: emptyDetail,
    };
  }

  // Cached rows are age-filtered on read; apply the same rule to what was just scraped
  // (ATS boards still list some years-old postings).
  const stalenessPolicy = getJobStalenessPolicy();
  const scrapeTimeMs = Date.now();
  const currentScrapedJobs = stalenessPolicy
    ? scrapedJobs.filter((job) => !isStaleScrapedJob(job, scrapeTimeMs, stalenessPolicy, scrapeTimeMs))
    : scrapedJobs;
  const mergedJobs = existingCachedJobs
    ? mergeJobsForCache(currentScrapedJobs, existingCachedJobs, component.name)
    : currentScrapedJobs;

  if (existingCachedJobs) {
    const scrapedJobKeys = new Set(scrapedJobs.map((job) => buildJobMergeKey(job)));
    for (const job of mergedJobs) {
      tagJobsWithLoadOrigin(
        [job],
        component.name,
        scrapedJobKeys.has(buildJobMergeKey(job)) ? 'source' : 'cache',
      );
    }
  } else {
    tagJobsWithLoadOrigin(mergedJobs, component.name, 'source');
  }

  let newJobsCount = scrapedJobs.length;
  let newJobs: ScrapedJob[] = scrapedJobs;
  if (existingCachedJobs) {
    const { scrapedOnly, cacheOnly, overlap } = getMergeBreakdown(scrapedJobs, existingCachedJobs);
    newJobsCount = scrapedOnly;
    const cachedJobKeys = new Set(existingCachedJobs.map((job) => buildJobMergeKey(job)));
    newJobs = scrapedJobs.filter((job) => !cachedJobKeys.has(buildJobMergeKey(job)));
    const refreshMode = forceRefreshFromSource ? 'forced' : 'ttl-refresh';
    console.log(
      `[CacheMerge] ${component.name} (${refreshMode}): scrapedOnly=${scrapedOnly}, cacheOnly=${cacheOnly}, overlap=${overlap}, mergedTotal=${mergedJobs.length}`,
    );
  }

  logNewScrapedJobs(component.name, newJobs);

  const completed = !timedOut && !incompleteReason;
  // Only a complete run marks the component fresh; a partial one resumes on the next startup.
  await writeScrapedJobs(component.name, scrapedJobs, { markFresh: completed });
  console.log(
    `Scraped ${scrapedJobs.length} jobs from ${component.name}${completed ? '' : ` (partial: ${incompleteReason})`} and updated cache with ${mergedJobs.length} merged jobs`,
  );

  return {
    jobs: mergedJobs,
    refreshedFromSource: true,
    newJobsCount,
    status: completed ? 'scraped' : 'scraped-partial',
    detail: completed ? undefined : incompleteReason,
  };
}
