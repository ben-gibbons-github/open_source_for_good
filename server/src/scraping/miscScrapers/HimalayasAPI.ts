import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { emitPartialScrapedJobs, getScrapeDeadlineMs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { getHostRateLimitRemainingMs, isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// The API lists every job on Himalayas (about 96,000 remote jobs in September 2026) but
// returns at most 20 per page, whatever `limit` asks for, so the offset advances by what
// came back. Newest pages are re-read daily, the deep catalogue weekly.
const HIMALAYAS_API_URL = 'https://himalayas.app/jobs/api';
const HIMALAYAS_PAGE_SIZE = 20;
const DEFAULT_MAX_HIMALAYAS_PAGES = 6_000;
const DAILY_SCOPE_OFFSET = 1_000;
const REQUEST_DELAY_MS = 300;
// Himalayas answers 429 after 100 requests; wait out each cooldown and carry on.
const MAX_RATE_LIMIT_PAUSES = 30;

interface HimalayasJob {
  title?: string;
  companyName?: string;
  employmentType?: string;
  locationRestrictions?: string[];
  categories?: string[];
  parentCategories?: string[];
  seniority?: string[];
  description?: string;
  minSalary?: number | null;
  maxSalary?: number | null;
  currency?: string | null;
  salaryPeriod?: string | null;
  timezoneRestrictions?: number[];
  pubDate?: number;
  applicationLink?: string;
  guid?: string;
}

interface HimalayasResponse {
  offset?: number;
  limit?: number;
  totalCount?: number;
  jobs?: HimalayasJob[];
}

function stripHtml(value: string): string {
  return value.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
}

function getMaxPages(): number {
  const parsed = Number.parseInt(process.env.HIMALAYAS_MAX_PAGES || '', 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : DEFAULT_MAX_HIMALAYAS_PAGES;
}

function mapHimalayasJob(job: HimalayasJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const sourceUrl = String(job.applicationLink || job.guid || '').trim();
  if (!title || !sourceUrl) {
    return null;
  }

  const locations = Array.isArray(job.locationRestrictions)
    ? job.locationRestrictions.map((location) => String(location).trim()).filter(Boolean)
    : [];
  const location = locations.join(', ') || 'Remote';
  const posted = Number.isFinite(job.pubDate) ? new Date(Number(job.pubDate) * 1000).toISOString() : undefined;

  return {
    title,
    company: String(job.companyName ?? 'Unknown Company').trim() || 'Unknown Company',
    location,
    remote: 'Remote',
    type: String(job.employmentType ?? 'Unknown').trim() || 'Unknown',
    sourceUrl,
    posted,
    description: stripHtml(String(job.description ?? '')),
    tags: [
      ...(Array.isArray(job.parentCategories) ? job.parentCategories : []),
      ...(Array.isArray(job.categories) ? job.categories : []),
      ...(Array.isArray(job.seniority) ? job.seniority : []),
      'Himalayas',
    ].filter(Boolean),
    ...postedSalary(salaryFromRange(job.minSalary, job.maxSalary, job.currency, salaryPeriodFromLabel(job.salaryPeriod))),
    meta: [
      ...(job.seniority ?? []).flatMap((level) => seniorityPairs(level)),
      ...metaPairs('employment_type', job.employmentType ?? ''),
      ...metaPairs('sector', job.parentCategories ?? []),
      ...metaPairs('category', (job.categories ?? []).map((category) => String(category).replace(/-/g, ' '))),
      ['workplace_type', 'remote'],
      ...metaPairs('remote_country', (job.locationRestrictions ?? []).slice(0, 10)),
    ],
  };
}

export async function fetchAllHimalayasJobs(): Promise<ScrapedJob[]> {
  const dedup = new Map<string, NormalizedPortalJob>();
  let offset = 0;
  let pages = 0;
  let totalCount = 0;
  let stopReason: string | null = null;
  let rateLimitPauses = 0;

  while (pages < getMaxPages()) {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      break;
    }
    const url = new URL(HIMALAYAS_API_URL);
    url.searchParams.set('limit', String(HIMALAYAS_PAGE_SIZE));
    url.searchParams.set('offset', String(offset));

    let payload: HimalayasResponse;
    let fromCache = false;
    try {
      const response = await scraperFetch(url.toString(), {
        method: 'GET',
        signal: AbortSignal.timeout(30_000),
        headers: { Accept: 'application/json' },
      }, { cacheScope: cacheScopeForDays(offset < DAILY_SCOPE_OFFSET ? 1 : 7) });
      if (!response.ok) throw new Error(`Himalayas returned ${response.status} ${response.statusText}`);
      payload = await response.json() as HimalayasResponse;
      fromCache = response.fromCache;
    } catch (error) {
      const waitMs = getHostRateLimitRemainingMs(HIMALAYAS_API_URL) + 5_000;
      const deadlineMs = getScrapeDeadlineMs();
      if (isRateLimitedScrapeError(error) && rateLimitPauses < MAX_RATE_LIMIT_PAUSES && (deadlineMs === null || Date.now() + waitMs < deadlineMs)) {
        rateLimitPauses += 1;
        scrapeLog.info(`[HimalayasAPI] rate-limited at offset ${offset}; pausing ${Math.round(waitMs / 1000)}s (pause ${rateLimitPauses}/${MAX_RATE_LIMIT_PAUSES}).`);
        await new Promise((resolve) => setTimeout(resolve, waitMs));
        continue;
      }
      stopReason = isRateLimitedScrapeError(error) ? 'rate-limited' : `error at offset ${offset}`;
      scrapeLog.warn('[HimalayasAPI] Stopped:', String(error));
      break;
    }

    const jobs = Array.isArray(payload.jobs) ? payload.jobs : [];
    const pageJobs = jobs.map(mapHimalayasJob).filter((job): job is NormalizedPortalJob => job !== null);
    const newJobs = pageJobs.filter((job) => !dedup.has(job.sourceUrl));
    for (const job of pageJobs) dedup.set(job.sourceUrl, job);
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Himalayas', newJobs));

    pages += 1;
    offset += jobs.length;
    totalCount = Number(payload.totalCount ?? totalCount);
    if (jobs.length === 0 || (totalCount > 0 && offset >= totalCount)) break;
    if (!fromCache) await new Promise((resolve) => setTimeout(resolve, REQUEST_DELAY_MS));
  }

  if (stopReason || (totalCount > 0 && offset < totalCount)) reportScrapeIncomplete(stopReason ?? 'page-budget');
  scrapeLog.info(`[HimalayasAPI] ${dedup.size} job(s) of ${totalCount} listed from ${pages} page(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('Himalayas', Array.from(dedup.values()));
}
