import { AsyncLocalStorage } from 'node:async_hooks';
import { isDiskNearlyFull } from './DiskSpace.js';

import type { ScrapedJob } from './ScrapedJob.js';

/**
 * Per-component scrape context. Lets deeply nested scraper code know how much
 * time it has left, hand back partial results before a timeout, and apply the
 * component's HTTP cache policy, without threading params through every
 * scraper class.
 */
interface ScrapeRunContext {
  componentName: string;
  deadlineMs: number;
  /** How long pages fetched by this component stay cached; null uses the global default. */
  httpCacheTtlMs: number | null;
  onPartialJobs?: (jobs: ScrapedJob[]) => Promise<void> | void;
  /** Set when the scraper stopped before covering everything it planned to. */
  incompleteReason?: string;
  /**
   * The run saves the jobs handed back through emitPartialScrapedJobs as it goes (the database path), so a scraper may
   * keep only counts and return streamedJobs() instead of every job (2026-10-07: EURES and Workday held up to three
   * copies of every job until the end of their runs, and the server reached 17 GB).
   */
  streaming?: boolean;
}

const scrapeRunContext = new AsyncLocalStorage<ScrapeRunContext>();
const forbiddenIsPerResourceContext = new AsyncLocalStorage<boolean>();

// Leave room for merging and persisting results after a scraper stops.
const DEADLINE_SAFETY_MARGIN_MS = 20_000;

export function runWithScrapeRunContext<T>(context: ScrapeRunContext, callback: () => Promise<T>): Promise<T> {
  return scrapeRunContext.run(context, callback);
}

/** Epoch ms after which a scraper should stop starting new work, or null outside a scrape run. */
export function getScrapeDeadlineMs(): number | null {
  const context = scrapeRunContext.getStore();
  return context ? context.deadlineMs - DEADLINE_SAFETY_MARGIN_MS : null;
}

/** Whether a scraper should stop now: its time is up, or the disk is nearly full (DiskSpace.ts). */
export function isScrapeDeadlineReached(nowMs = Date.now()): boolean {
  const deadlineMs = getScrapeDeadlineMs();
  return (deadlineMs !== null && nowMs >= deadlineMs) || isDiskNearlyFull(nowMs);
}

/** The component and TTL the HTTP cache policy starts from; null outside a scrape run. */
export function getScrapeHttpCacheSettings(): { componentName: string; ttlMs: number | null } | null {
  const context = scrapeRunContext.getStore();
  return context ? { componentName: context.componentName, ttlMs: context.httpCacheTtlMs } : null;
}

/**
 * Marks this run as partial (deadline, rate limit, request budget). The loader
 * keeps the jobs but doesn't mark the component fresh, so the next run resumes.
 */
export function reportScrapeIncomplete(reason: string): void {
  const context = scrapeRunContext.getStore();
  if (context && !context.incompleteReason) {
    context.incompleteReason = reason;
  }
}

/**
 * Some APIs (e.g. Jooble) answer 403 when throttling, so 403 cools down the whole
 * host by default. Per-company ATS boards use 403 for a single private board;
 * run those requests here so one closed board doesn't block the platform.
 */
export function runTreating403AsPerResource<T>(callback: () => Promise<T>): Promise<T> {
  return forbiddenIsPerResourceContext.run(true, callback);
}

export function shouldTreat403AsRateLimit(): boolean {
  return forbiddenIsPerResourceContext.getStore() !== true;
}

/**
 * Hands jobs found so far back to the loader. If the scraper later times out,
 * everything emitted here is kept instead of being discarded.
 */
export async function emitPartialScrapedJobs(jobs: ScrapedJob[]): Promise<void> {
  if (jobs.length === 0) {
    return;
  }
  await scrapeRunContext.getStore()?.onPartialJobs?.(jobs);
}

const STREAMED = Symbol('streamed scrape');

/** True when this run saves what the scraper hands back as it goes, so the scraper needn't keep the jobs. */
export function isStreamingScrape(): boolean {
  return scrapeRunContext.getStore()?.streaming === true;
}

/** What a streaming scraper returns once every job has gone through emitPartialScrapedJobs: no jobs, and their count. */
export function streamedJobs(count: number): ScrapedJob[] {
  return Object.assign([] as ScrapedJob[], { [STREAMED]: count });
}

/** Whether a scraper's result is streamedJobs(): its jobs were all handed back (and saved) as it went. */
export function isStreamedJobs(jobs: readonly ScrapedJob[]): boolean {
  return typeof (jobs as { [STREAMED]?: number })[STREAMED] === 'number';
}

/** How many jobs a scraper's result stands for: a streamed result's count, else its length. */
export function scrapedJobCount(jobs: readonly ScrapedJob[]): number {
  const streamed = (jobs as { [STREAMED]?: number })[STREAMED];
  return typeof streamed === 'number' ? streamed : jobs.length;
}
