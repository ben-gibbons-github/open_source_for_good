// DISABLED (WorkforceAustralia): do not scrape this source. Why: robots.txt disallows the whole site
// for crawlers other than named search engines. Only re-enable if its robots.txt comes to allow the
// pages it needs. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see
// ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { getHostRateLimitRemainingMs, isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// Workforce Australia is the Australian Government's job board (about 271,000 vacancies in
// September 2026), searchable through the public API its own site uses. A query pages 100 jobs at
// a time up to page 1,000, so the listing is walked one industry at a time (the largest industry
// has ~55,000 jobs). Industry codes are probed each run since there is no public list of them.
const SEARCH_URL = 'https://www.workforceaustralia.gov.au/api/v1/global/vacancies';
const JOB_URL = 'https://www.workforceaustralia.gov.au/individuals/jobs/details/';
const PAGE_SIZE = 100;
const MAX_PAGE = 1_000;
const INDUSTRY_CODE_RANGE: [number, number] = [100, 199];
// It rate-limits bursts (~6 requests/s tripped it after ~230), so requests are spaced out (3 workers
// of ~1.4s requests stay near 1.5/s) and a limit pauses every worker for the host cooldown, then
// continues more slowly. ~272,000 vacancies in September 2026: ~2,800 requests, under an hour.
const CONCURRENCY = 3;
const REQUEST_DELAY_MS = 500;
const MAX_RATE_LIMIT_PAUSES = 8;
const FALLBACK_RATE_LIMIT_WAIT_MS = 60_000;

interface CodeLabel { code?: string; label?: string }
interface WorkforceVacancy {
  vacancyId?: number;
  title?: string;
  employerName?: string;
  description?: string;
  creationDate?: string;
  suburb?: string;
  state?: string;
  postCode?: string;
  latitude?: string;
  longitude?: string;
  workType?: CodeLabel;
  occupation?: CodeLabel;
  industry?: CodeLabel;
  tenure?: CodeLabel;
  salary?: CodeLabel;
  site?: CodeLabel;
  positionsAvailable?: number;
}
interface SearchResponse { totalCount?: number; results?: Array<{ result?: WorkforceVacancy }> }

function titleCase(value: string): string {
  return value.toLowerCase().replace(/(^|[\s'-])(\p{L})/gu, (_match, separator: string, letter: string) => `${separator}${letter.toUpperCase()}`);
}

export function mapWorkforceVacancy(vacancy: WorkforceVacancy): NormalizedPortalJob | null {
  const title = String(vacancy.title ?? '').trim();
  // Most vacancies arrive through job boards (Adzuna, CareerOne, Jora) that don't pass the employer
  // on: they're kept as "Employer not named" (never AI-audited, not listed as a company).
  const company = String(vacancy.employerName ?? '').trim() || UNNAMED_EMPLOYER;
  if (!vacancy.vacancyId || !title) return null;
  const suburb = titleCase(String(vacancy.suburb ?? '').trim());
  const lat = Number(vacancy.latitude);
  const lon = Number(vacancy.longitude);
  const workType = String(vacancy.workType?.code ?? '').toUpperCase();
  return {
    title,
    company,
    location: [suburb, vacancy.state, 'Australia'].filter(Boolean).join(', '),
    remote: 'Unknown',
    type: workType === 'P' ? 'Part-time' : workType === 'C' ? 'Casual' : 'Full-time',
    sourceUrl: `${JOB_URL}${vacancy.vacancyId}`,
    posted: vacancy.creationDate ? `${vacancy.creationDate.replace(/Z?$/, '')}Z` : undefined,
    description: String(vacancy.description ?? '').replace(/\r\n?/g, '\n').trim(),
    tags: ['WorkforceAustralia', 'AU', ...[vacancy.occupation?.label, vacancy.industry?.label].map((label) => String(label ?? '').trim()).filter(Boolean)],
    meta: [
      ...metaPairs('employment_type', String(vacancy.workType?.label ?? '').replace(/ position$/i, '').toLowerCase()),
      ...metaPairs('contract_type', String(vacancy.tenure?.label ?? '').replace(/ position$/i, '').toLowerCase()),
      ...metaPairs('industry', vacancy.industry?.label ?? ''),
      ...metaPairs('occupation', vacancy.occupation?.label ?? ''),
      // "Award", "Above Award", "Hourly Rate": how pay is set, not an amount.
      ...metaPairs('pay_type', /not specified/i.test(vacancy.salary?.label ?? '') ? '' : vacancy.salary?.label ?? ''),
      ...metaPairs('via', String(vacancy.site?.label ?? '').replace(/ SITE$/, '')),
      ...(Number(vacancy.positionsAvailable) > 1 ? metaPairs('openings', String(vacancy.positionsAvailable)) : []),
    ],
    lat: Number.isFinite(lat) && lat !== 0 ? lat : undefined,
    lon: Number.isFinite(lon) && lon !== 0 ? lon : undefined,
  };
}

async function fetchSearchPage(params: Record<string, string>, page: number, pageSize = PAGE_SIZE): Promise<{ data: SearchResponse; fromCache: boolean }> {
  // Tests point this elsewhere so their cached pages never collide with real ones.
  const url = new URL(process.env.WORKFORCE_AUSTRALIA_SEARCH_URL || SEARCH_URL);
  url.searchParams.set('pageNumber', String(page));
  url.searchParams.set('pageSize', String(pageSize));
  url.searchParams.set('sort', 'DateAddedDescending');
  for (const [key, value] of Object.entries(params)) url.searchParams.set(key, value);
  const response = await scraperFetch(url.toString(), {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`Workforce Australia search returned ${response.status} ${response.statusText}`);
  return { data: await response.json() as SearchResponse, fromCache: response.fromCache };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchAllWorkforceAustraliaJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;

  let requestDelayMs = Number(process.env.WORKFORCE_AUSTRALIA_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS);
  let rateLimitPauses = 0;
  let pausedUntilMs = 0;
  const fetchCounted = async (params: Record<string, string>, page: number, pageSize?: number): Promise<SearchResponse | null> => {
    for (;;) {
      if (stopReason) return null;
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        return null;
      }
      const waitMs = pausedUntilMs - Date.now();
      if (waitMs > 0) {
        await sleep(waitMs);
        continue;
      }
      try {
        const result = await fetchSearchPage(params, page, pageSize);
        if (!result.fromCache) {
          requests += 1;
          await sleep(requestDelayMs);
        }
        return result.data;
      } catch (error) {
        if (!isRateLimitedScrapeError(error)) {
          scrapeLog.warn(`[WorkforceAustralia] Failed ${JSON.stringify(params)} page=${page}: ${String(error)}`);
          return null;
        }
        if (Date.now() >= pausedUntilMs) {
          rateLimitPauses += 1;
          if (rateLimitPauses > MAX_RATE_LIMIT_PAUSES) {
            stopReason = 'rate-limited';
            return null;
          }
          const cooldownMs = getHostRateLimitRemainingMs(SEARCH_URL) || FALLBACK_RATE_LIMIT_WAIT_MS;
          requestDelayMs = Math.max(250, requestDelayMs * 2);
          scrapeLog.warn(`[WorkforceAustralia] Rate limited; pausing ${Math.round(cooldownMs / 1000)}s (pause ${rateLimitPauses}/${MAX_RATE_LIMIT_PAUSES}), then ${requestDelayMs}ms between requests.`);
          pausedUntilMs = Date.now() + cooldownMs;
        }
      }
    }
  };

  // Every industry with jobs, found by probing the code range with one-result queries.
  const overall = Number((await fetchCounted({}, 1, 1))?.totalCount ?? 0);
  const industries: Array<{ code: string; total: number }> = [];
  const codes = Array.from({ length: INDUSTRY_CODE_RANGE[1] - INDUSTRY_CODE_RANGE[0] + 1 }, (_, index) => INDUSTRY_CODE_RANGE[0] + index);
  let nextCode = 0;
  await Promise.all(Array.from({ length: CONCURRENCY }, async () => {
    while (!stopReason && nextCode < codes.length) {
      const code = String(codes[nextCode++]);
      const total = Number((await fetchCounted({ industryCode: code }, 1, 1))?.totalCount ?? 0);
      if (total > 0) industries.push({ code, total });
    }
  }));
  industries.sort((a, b) => Number(a.code) - Number(b.code));
  const covered = industries.reduce((sum, industry) => sum + industry.total, 0);
  if (covered < overall) {
    scrapeLog.warn(`[WorkforceAustralia] Industries cover ${covered} of ${overall} vacancies; the rest are skipped.`);
  }

  const tasks = industries.flatMap(({ code, total }) =>
    Array.from({ length: Math.min(MAX_PAGE, Math.ceil(total / PAGE_SIZE)) }, (_, index) => ({ code, page: index + 1 })));
  let next = 0;
  const worker = async (): Promise<void> => {
    while (!stopReason && next < tasks.length) {
      const { code, page } = tasks[next++];
      const data = await fetchCounted({ industryCode: code }, page);
      if (!data) continue;
      const pageJobs = (data.results ?? []).map((item) => (item.result ? mapWorkforceVacancy(item.result) : null))
        .filter((job): job is NormalizedPortalJob => job !== null);
      const newJobs = pageJobs.filter((job) => !byUrl.has(job.sourceUrl));
      for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: 'WorkforceAustralia', query: `industryCode=${code}`, page, jobsFound: pageJobs.length, sourceUrls: pageJobs.map((job) => job.sourceUrl) });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('WorkforceAustralia', newJobs));
    }
  };
  await Promise.all(Array.from({ length: CONCURRENCY }, () => worker()));

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[WorkforceAustralia] ${byUrl.size} job(s) from ${industries.length} industries, ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('WorkforceAustralia', Array.from(byUrl.values()));
}
