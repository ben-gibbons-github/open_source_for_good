// DISABLED (K12JobSpot): do not scrape this source. Why: k12jobspot.com terms forbid data mining,
// robots and similar data gathering tools (https://www.k12jobspot.com/TermsOfUse). Only re-enable with
// the source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// K12JobSpot (Frontline Education) lists the K-12 postings of school districts that hire through
// Frontline's AppliTrack. Its sitemaps name every open posting (~48k), and api.k12jobspot.com serves
// each one as JSON: school, place, grade levels, subject areas, schedule and the posting text. A
// posting is fetched once and kept in the HTTP cache, so after the first run only new ones cost a
// request; a posting drops out when the sitemaps stop listing it.
const SITEMAP_INDEX_URL = 'https://www.k12jobspot.com/sitemap/sitemap-index.xml';
const API_URL = 'https://api.k12jobspot.com/api/Jobs/';
const JOB_URL = 'https://www.k12jobspot.com/Job/';
const DEFAULT_CONCURRENCY = 4;
const REQUEST_DELAY_MS = 150;
const DEFAULT_MAX_FETCHES = 25_000;
// Some districts leave evergreen postings up for years.
const MAX_AGE_MS = 2 * 365 * 24 * 60 * 60 * 1000;

interface K12Place { address?: string; city?: string; regionCode?: string; postalCode?: string; isRemote?: boolean; name?: string }

interface K12Job {
  id?: number;
  title?: string;
  postedDate?: string;
  hiringOrganization?: string;
  location?: K12Place;
  jobLocation?: K12Place[];
  types?: string[];
  positionAreas?: string[];
  gradeLevels?: string[];
  neighborhoodTypes?: string[];
  startDateTypeDescription?: string;
  endDateTypeDescription?: string;
  certification?: string;
  certificationAgency?: string;
  certificationSummary?: string;
  paragraphs?: Array<{ content?: string }>;
}

function place(value: K12Place | undefined): string {
  return [value?.city, value?.regionCode].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
}

export function mapK12Job(job: K12Job, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const company = String(job.hiringOrganization ?? '').trim();
  if (!job.id || !title || !company) return null;
  const postedMs = Date.parse(String(job.postedDate ?? ''));
  if (Number.isFinite(postedMs) && nowMs - postedMs > MAX_AGE_MS) return null;
  const places = Array.from(new Set([place(job.location), ...(job.jobLocation ?? []).map(place)].filter(Boolean)));
  const types = (job.types ?? []).join(' ');
  const certification = [job.certification, job.certificationAgency].map((part) => String(part ?? '').trim()).filter(Boolean).join(' - ');
  const meta: JobMetaTag[] = [
    ['sector', 'education'],
    ...metaPairs('category', job.positionAreas ?? []),
    ...metaPairs('grade_level', job.gradeLevels ?? []),
    ...metaPairs('employment_type', job.types ?? []),
    ...metaPairs('start_date', job.startDateTypeDescription ?? ''),
    ...metaPairs('closing', job.endDateTypeDescription ?? ''),
    ...metaPairs('community', job.neighborhoodTypes ?? []),
    ...metaPairs('certification', certification),
  ];
  return {
    title,
    company,
    location: places.length > 0 ? `${places.slice(0, 3).join('; ')}${places.length > 1 ? ';' : ','} United States` : 'United States',
    remote: job.location?.isRemote ? 'Remote' : 'Unknown',
    type: /part/i.test(types) && !/full/i.test(types) ? 'Part-time' : /substitute|temporary/i.test(types) ? 'Temporary' : 'Full-time',
    sourceUrl: `${JOB_URL}${job.id}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: sanitizeJobDescription([
      ...(job.paragraphs ?? []).map((paragraph) => paragraph.content ?? ''),
      job.certificationSummary ? `Requirements: ${job.certificationSummary}` : '',
    ].filter(Boolean).join('\n\n')),
    tags: ['K12JobSpot', 'Education'],
    meta,
  };
}

/** Job ids named in the job sitemaps (".../Job/107489"). */
export function parseK12JobIds(xml: string): number[] {
  return Array.from(xml.matchAll(/\/Job\/(\d+)<\/loc>/g), (match) => Number(match[1]));
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchText(url: string, days: number): Promise<{ body: string; fromCache: boolean; status: number }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json, application/xml;q=0.9' },
  }, { cacheScope: cacheScopeForDays(days) });
  return { body: response.ok ? await response.text() : '', fromCache: Boolean(response.fromCache), status: response.status };
}

export async function fetchAllK12JobSpotJobs(): Promise<ScrapedJob[]> {
  const index = await fetchText(process.env.K12JOBSPOT_SITEMAP_URL || SITEMAP_INDEX_URL, 1);
  const sitemaps = Array.from(index.body.matchAll(/<loc>([^<]*jobs-sitemap[^<]*)<\/loc>/g), (match) => match[1]);
  const ids: number[] = [];
  for (const sitemap of sitemaps) ids.push(...parseK12JobIds((await fetchText(sitemap, 1)).body));
  // Newest first (ids grow over time): the fetch budget goes to current postings, not old evergreen ones.
  const unique = Array.from(new Set(ids)).sort((a, b) => b - a);
  scrapeLog.info(`[K12JobSpot] ${unique.length} posting(s) in ${sitemaps.length} sitemap(s).`);

  const byUrl = new Map<string, NormalizedPortalJob>();
  const pending: NormalizedPortalJob[] = [];
  let fetched = 0;
  let missing = 0;
  let stopReason: string | null = null;
  const maxFetches = Number(process.env.K12JOBSPOT_MAX_FETCHES || DEFAULT_MAX_FETCHES);
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = pending.splice(0);
    recordPageJobCount({ sourceName: 'K12JobSpot', query: 'sitemap', page: 1, jobsFound: batch.length, sourceUrls: batch.map((job) => job.sourceUrl) });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('K12JobSpot', batch));
  };

  let next = 0;
  const worker = async () => {
    while (next < unique.length && !stopReason) {
      const id = unique[next++];
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        return;
      }
      try {
        // Postings rarely change; a cached one is reused for two weeks.
        const { body, fromCache, status } = await fetchText(`${API_URL}${id}`, 14);
        if (!fromCache) {
          fetched += 1;
          if (fetched >= maxFetches) stopReason = 'fetch budget';
          await sleep(Number(process.env.K12JOBSPOT_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
        }
        if (!body) {
          if (status === 404) missing += 1;
          continue;
        }
        const job = mapK12Job(JSON.parse(body) as K12Job);
        if (!job || byUrl.has(job.sourceUrl)) continue;
        byUrl.set(job.sourceUrl, job);
        pending.push(job);
        if (pending.length >= 500) await flush();
      } catch (error) {
        if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
        else scrapeLog.warn(`[K12JobSpot] Posting ${id} failed: ${String(error)}`);
      }
    }
  };
  await Promise.all(Array.from({ length: Number(process.env.K12JOBSPOT_CONCURRENCY || DEFAULT_CONCURRENCY) }, worker));
  await flush();

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[K12JobSpot] ${byUrl.size} job(s); ${fetched} fetched, ${missing} gone${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('K12JobSpot', Array.from(byUrl.values()));
}
