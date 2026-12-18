import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// EdJoin is where California's school districts, county offices of education, charter schools and
// community colleges post their openings: teachers, aides, bus drivers, custodians, nurses,
// counselors (~4,400 postings in late September, several times that in spring). Its search returns
// JSON, 500 postings per request; each posting's page carries the full description as schema.org
// JobPosting data, fetched once per posting (pages are cached).
const LIST_URL = 'https://www.edjoin.org/Home/LoadJobs';
const JOB_URL = 'https://www.edjoin.org/Home/JobPosting/';
const PAGE_SIZE = 500;
const DETAIL_CONCURRENCY = 3;
const REQUEST_DELAY_MS = 250;
// EdJoin's pay labels (its LoadJobs data, 2026-10-05): "Per Hour" (half of all postings), "Annually", "Monthly", "Daily",
// "Bi-weekly", "Semi-Monthly" and "Stipend". "Per Hour" was missing, so half of EdJoin's pay was stored without a period and
// left out of every pay measure (the salaries yardstick, experiments/2026-10-05_salaries_baseline.ipynb). Bi-weekly and
// semi-monthly amounts are stored as a week's and a month's pay; a stipend is a lump sum, with no period.
const PAY_PERIODS: Record<string, [string, number]> = {
  annually: ['year', 1], monthly: ['month', 1], daily: ['day', 1], hourly: ['hour', 1], 'per hour': ['hour', 1],
  'bi-weekly': ['week', 0.5], 'semi-monthly': ['month', 2],
};

interface EdJoinPosting {
  postingID?: number;
  positionTitle?: string;
  districtName?: string;
  city?: string;
  stateName?: string;
  countyName?: string;
  postingDate?: string;
  FullTimePartTime?: string;
  jobType?: string;
  PayRangeFrom?: string;
  PayRangeTo?: string;
  PayRangeDropdown?: string;
  SingleRate?: string;
  SingleRateDropdown?: string;
}

interface EdJoinListResponse {
  totalPages?: number;
  totalRecords?: number;
  data?: EdJoinPosting[];
}

/** "/Date(1790294400000)/" -> ISO date. */
function parseEdJoinDate(value: string | undefined): string | undefined {
  const ms = Number(String(value ?? '').match(/\/Date\((-?\d+)\)\//)?.[1]);
  return Number.isFinite(ms) && ms > 0 ? new Date(ms).toISOString() : undefined;
}

function money(value: string | undefined): number | undefined {
  const number = Number(String(value ?? '').replace(/[$,\s]/g, ''));
  return Number.isFinite(number) && number > 0 ? number : undefined;
}

export function mapEdJoinPosting(posting: EdJoinPosting): NormalizedPortalJob | null {
  const title = String(posting.positionTitle ?? '').trim();
  const company = String(posting.districtName ?? '').trim();
  if (!posting.postingID || !title || !company) return null;
  const state = String(posting.stateName ?? '').trim() || 'California';
  const city = String(posting.city ?? '').trim();
  const county = String(posting.countyName ?? '').trim();
  const single = money(posting.SingleRate);
  const [period, scale] = PAY_PERIODS[String((single ? posting.SingleRateDropdown : posting.PayRangeDropdown) ?? '').trim().toLowerCase()] ?? [undefined, 1];
  const pay = (value: number | undefined) => (value === undefined ? undefined : Math.round(value * scale * 100) / 100);
  const jobType = String(posting.jobType ?? '').trim();
  return {
    title,
    company,
    location: city ? `${city}, ${state}` : county ? `${county} County, ${state}` : state,
    remote: 'Unknown',
    type: /part/i.test(String(posting.FullTimePartTime ?? '')) ? 'Part-time' : 'Full-time',
    sourceUrl: `${JOB_URL}${posting.postingID}`,
    posted: parseEdJoinDate(posting.postingDate),
    salaryMin: pay(single ?? money(posting.PayRangeFrom)),
    salaryMax: pay(single ?? money(posting.PayRangeTo)),
    salaryCurrency: 'USD',
    salaryPeriod: period,
    description: jobType,
    tags: ['EdJoin', 'Education', ...(jobType ? [jobType] : [])],
    meta: [
      ['sector', 'education'],
      ...metaPairs('category', jobType),
      ...metaPairs('employment_type', posting.FullTimePartTime ?? ''),
      ...metaPairs('county', county),
    ],
  };
}

/** The description from a posting page's schema.org JobPosting data. */
export function parseEdJoinDescription(html: string): string {
  for (const match of html.matchAll(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/g)) {
    try {
      const data = JSON.parse(match[1]) as { '@type'?: string; description?: string };
      if (data['@type'] === 'JobPosting' && data.description) return sanitizeJobDescription(data.description);
    } catch {
      // Not JSON: keep looking.
    }
  }
  return '';
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchListPage(page: number): Promise<EdJoinListResponse> {
  const params = new URLSearchParams({
    rows: String(PAGE_SIZE), page: String(page), sort: 'postingDate', sortVal: '0', order: 'desc', keywords: '', location: '',
    searchType: 'all', regions: '', jobTypes: '', days: '0', empType: '', catID: '0', onlineApps: 'false',
    recruitmentCenterID: '0', stateID: '0', regionID: '0', districtID: '0', searchID: '0',
  });
  const response = await scraperFetch(`${process.env.EDJOIN_LIST_URL || LIST_URL}?${params}`, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`EdJoin search returned ${response.status} ${response.statusText}`);
  return await response.json() as EdJoinListResponse;
}

async function fetchDescription(sourceUrl: string): Promise<{ description: string; fromCache: boolean }> {
  const response = await scraperFetch(sourceUrl, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  });
  if (!response.ok) throw new Error(`EdJoin posting returned ${response.status} ${response.statusText}`);
  return { description: parseEdJoinDescription(await response.text()), fromCache: response.fromCache };
}

export async function fetchAllEdJoinJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let stopReason: string | null = null;
  let pages = 1;
  for (let page = 1; page <= pages && !stopReason; page += 1) {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      break;
    }
    try {
      const data = await fetchListPage(page);
      pages = Math.max(1, Number(data.totalPages ?? 1));
      const jobs = (data.data ?? []).map(mapEdJoinPosting).filter((job): job is NormalizedPortalJob => job !== null);
      for (const job of jobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: 'EdJoin', query: 'all', page, jobsFound: jobs.length, sourceUrls: jobs.map((job) => job.sourceUrl) });
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[EdJoin] Failed page=${page}: ${String(error)}`);
      break;
    }
  }

  // Descriptions: one page per posting, new postings only after the first run (the rest are cached).
  const jobs = Array.from(byUrl.values());
  let next = 0;
  let requests = 0;
  const withDescriptions: NormalizedPortalJob[] = [];
  const flush = async (force: boolean) => {
    if (withDescriptions.length >= 200 || (force && withDescriptions.length > 0)) {
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('EdJoin', withDescriptions.splice(0)));
    }
  };
  await Promise.all(Array.from({ length: DETAIL_CONCURRENCY }, async () => {
    while (!stopReason && next < jobs.length) {
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        return;
      }
      const job = jobs[next++];
      try {
        const { description, fromCache } = await fetchDescription(job.sourceUrl);
        if (description) job.description = description;
        if (!fromCache) {
          requests += 1;
          await sleep(Number(process.env.EDJOIN_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
        }
      } catch (error) {
        if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      }
      withDescriptions.push(job);
      await flush(false);
    }
  }));
  await flush(true);

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[EdJoin] ${byUrl.size} job(s) from ${pages} page(s), ${requests} posting page request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('EdJoin', jobs);
}
