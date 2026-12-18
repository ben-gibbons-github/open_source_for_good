// DISABLED (SchoolSpring): do not scrape this source. Why: PowerSchool's SchoolSpring terms forbid
// extracting data with bots and web crawlers (https://www.schoolspring.com/termsofuse). Only re-enable
// with the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// SchoolSpring (PowerSchool) is a national K-12 job board: school districts post teachers,
// substitutes, paraprofessionals, bus drivers, custodians, nurses (~78,000 postings from ~15,800
// employers in September 2026). Its public API lists 1,000 postings per request with title, place,
// date and the school or department posting it; each posting's own record adds the district (the
// employer), description, schedule, pay and exact locations. Records are read once per posting
// (cached) within a per-run budget, newest first, and a posting is returned once its record has
// been read, so it never appears under its school's name first.
// Postings shown for more than a year are left out: districts leave some open for years
// ("2019-2020 Grade 2 Teacher").
const API_URL = 'https://api.schoolspring.com/api/Jobs';
const BOARD = 'www.schoolspring.com';
const JOB_URL = 'https://www.schoolspring.com/?jobid=';
const PAGE_SIZE = 1_000;
const MAX_AGE_MS = 365 * 24 * 60 * 60 * 1000;
const DEFAULT_DETAIL_BUDGET = 25_000;
const DETAIL_CONCURRENCY = 3;
const REQUEST_DELAY_MS = 200;
const PAY_PERIODS: Record<string, string> = { hourly: 'hour', daily: 'day', weekly: 'week', monthly: 'month', annual: 'year', annually: 'year', yearly: 'year', salary: 'year' };

interface SchoolSpringListing {
  jobId?: number;
  employer?: string;
  title?: string;
  location?: string;
  displayDate?: string;
}

interface SchoolSpringDetail {
  jobBoards?: Array<{ jobBoardName?: string | null }>;
  jobInfo?: {
    employerName?: string | null;
    displayEmployer?: string | null;
    jobDescription?: string | null;
    requirements?: string | null;
    jobTypeName?: string | null;
    payMin?: number;
    payMax?: number;
    payTypeName?: string | null;
  };
  jobLocations?: Array<{ displayLocation?: string | null; latitude?: number | null; longitude?: number | null }>;
}

function apiUrl(path: string, params: Record<string, string> = {}): string {
  const query = new URLSearchParams({ domainName: BOARD, ...params });
  return `${process.env.SCHOOLSPRING_API_URL || API_URL}${path}?${query}`;
}

export function mapSchoolSpringListing(listing: SchoolSpringListing, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(listing.title ?? '').trim();
  const company = String(listing.employer ?? '').trim();
  if (!listing.jobId || !title || !company) return null;
  const postedMs = Date.parse(String(listing.displayDate ?? ''));
  if (Number.isFinite(postedMs) && nowMs - postedMs > MAX_AGE_MS) return null;
  const location = String(listing.location ?? '').trim();
  return {
    title,
    company,
    // "Multiple Locations" until the posting's record names them.
    location: location && !/^multiple locations$/i.test(location) ? location : 'Unknown',
    remote: 'Unknown',
    type: /part[\s-]?time|substitute/i.test(title) ? 'Part-time' : 'Full-time',
    sourceUrl: `${JOB_URL}${listing.jobId}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: '',
    tags: ['SchoolSpring', 'Education'],
    meta: [['sector', 'education']],
  };
}

// State education departments run consortium boards that repost their districts' jobs.
const CONSORTIUM_BOARD = /department of education|consortium/i;

/** Fills in a listing from the posting's own record: the district as employer, and the rest. */
export function applySchoolSpringDetail(job: NormalizedPortalJob, detail: SchoolSpringDetail): void {
  const info = detail.jobInfo ?? {};
  const school = job.company;
  const boards = (detail.jobBoards ?? []).map((board) => String(board.jobBoardName ?? '').trim()).filter((name) => name && !CONSORTIUM_BOARD.test(name));
  const district = boards[boards.length - 1] || String(info.employerName ?? '').trim();
  if (district) job.company = district;
  job.meta = [
    ...(job.meta ?? []),
    ...metaPairs('school', district && school !== district ? school : ''),
    ...metaPairs('employment_type', info.jobTypeName ?? ''),
  ];
  const description = sanitizeJobDescription([
    district && school && school !== district ? `School/department: ${school}.` : '',
    info.jobDescription,
    info.requirements,
  ].filter(Boolean).join('\n'));
  if (description) job.description = description;
  if (/part/i.test(String(info.jobTypeName ?? ''))) job.type = 'Part-time';
  else if (/full/i.test(String(info.jobTypeName ?? ''))) job.type = 'Full-time';
  if (Number(info.payMin) > 0 || Number(info.payMax) > 0) {
    job.salaryMin = Number(info.payMin) > 0 ? Number(info.payMin) : undefined;
    job.salaryMax = Number(info.payMax) > 0 ? Number(info.payMax) : undefined;
    job.salaryCurrency = 'USD';
    job.salaryPeriod = PAY_PERIODS[String(info.payTypeName ?? '').trim().toLowerCase()];
  }
  const places = (detail.jobLocations ?? []).filter((place) => String(place.displayLocation ?? '').trim());
  const names = Array.from(new Set(places.map((place) => String(place.displayLocation).trim())));
  if (names.length > 0) job.location = names.join('; ');
  const [first] = places;
  if (first && Number.isFinite(first.latitude) && Number.isFinite(first.longitude) && (first.latitude !== 0 || first.longitude !== 0)) {
    job.lat = Number(first.latitude);
    job.lon = Number(first.longitude);
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchJson<T>(url: string, cacheScope?: string): Promise<{ data: T; fromCache: boolean }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(90_000),
    headers: { Accept: 'application/json' },
  }, cacheScope ? { cacheScope } : {});
  if (!response.ok) throw new Error(`SchoolSpring returned ${response.status} ${response.statusText} for ${url}`);
  return { data: await response.json() as T, fromCache: response.fromCache };
}

export async function fetchAllSchoolSpringJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let pages = 0;
  const empty = { keyword: '', location: '', category: '', gradelevel: '', jobtype: '', organization: '', swLat: '', swLon: '', neLat: '', neLon: '' };
  for (let page = 1; !stopReason; page += 1) {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      break;
    }
    try {
      const url = apiUrl('/GetPagedJobsWithSearch', { ...empty, page: String(page), size: String(PAGE_SIZE), sortDateAscending: 'false' });
      // Newest first, so pages shift daily.
      const { data } = await fetchJson<{ value?: { jobsList?: SchoolSpringListing[] } }>(url, cacheScopeForDays(1));
      const listings = data.value?.jobsList ?? [];
      pages = page;
      const jobs = listings.map((listing) => mapSchoolSpringListing(listing)).filter((job): job is NormalizedPortalJob => job !== null);
      for (const job of jobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: 'SchoolSpring', query: 'all', page, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
      if (listings.length < PAGE_SIZE) break;
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[SchoolSpring] Failed page=${page}: ${String(error)}`);
      break;
    }
  }

  // Posting records, newest first: new postings each day, the rest from the cache.
  const jobs = Array.from(byUrl.values());
  let budget = Math.max(0, Number(process.env.SCHOOLSPRING_DETAIL_BUDGET ?? DEFAULT_DETAIL_BUDGET));
  let requests = 0;
  let next = 0;
  const detailed = new Set<NormalizedPortalJob>();
  const ready: NormalizedPortalJob[] = [];
  const flush = async (force: boolean) => {
    if (ready.length >= 500 || (force && ready.length > 0)) {
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('SchoolSpring', ready.splice(0)));
    }
  };
  await Promise.all(Array.from({ length: DETAIL_CONCURRENCY }, async () => {
    while (next < jobs.length) {
      const job = jobs[next++];
      if (!stopReason && budget > 0 && !isScrapeDeadlineReached()) {
        // Reserved before the request (workers run side by side), given back for cached records.
        budget -= 1;
        try {
          const id = job.sourceUrl.slice(JOB_URL.length);
          const { data, fromCache } = await fetchJson<{ value?: SchoolSpringDetail }>(apiUrl(`/${id}`));
          if (data.value) {
            applySchoolSpringDetail(job, data.value);
            detailed.add(job);
          }
          if (fromCache) {
            budget += 1;
          } else {
            requests += 1;
            await sleep(Number(process.env.SCHOOLSPRING_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
          }
        } catch (error) {
          if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
        }
      }
      if (detailed.has(job)) {
        ready.push(job);
        await flush(false);
      }
    }
  }));
  await flush(true);

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[SchoolSpring] ${detailed.size} of ${byUrl.size} listed job(s) with their records (${pages} page(s), ${requests} record request(s))${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('SchoolSpring', jobs.filter((job) => detailed.has(job)));
}
