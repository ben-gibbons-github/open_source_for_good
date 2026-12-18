import type { ScrapedJob } from '../core/ScrapedJob.js';
import { remoteFromText } from '../core/remoteFromText.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange } from '../core/SalaryText.js';
import { normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';

/** Reed rejected the API key; retrying can't help. */
class ReedAuthError extends Error {}

// Reed's search API lists every UK job on reed.co.uk (~85,000 in September 2026, mostly posted by
// agencies: drivers, carers, warehouse, admin, trades) with no keyword at all, 100 per request, but
// fails past the 10,000th result. Queries over that are split by who posted them (agency or
// employer), then by job type, then by salary band (bands overlap, and jobs without a salary
// match every band, so the same job can come back more than once).
const REED_API_URL = 'https://www.reed.co.uk/api/1.0/search';
const PAGE_SIZE = 100;
const RESULT_WINDOW = 10_000;
const REQUEST_DELAY_MS = 250;
// A day's pay at the UK minimum wage (£12.21 an hour from April 2025, for 7.5 hours) is about £90.
const REED_DAY_FLOOR = 90;
const SALARY_BANDS: Array<[number, number]> = [
  [0, 15_000], [15_000, 20_000], [20_000, 25_000], [25_000, 30_000], [30_000, 35_000], [35_000, 40_000],
  [40_000, 45_000], [45_000, 50_000], [50_000, 60_000], [60_000, 75_000], [75_000, 100_000], [100_000, 10_000_000],
];
const SPLITS: Array<Array<Record<string, string>>> = [
  [{ postedByRecruitmentAgency: 'true' }, { postedByDirectEmployer: 'true' }],
  [{ permanent: 'true' }, { temp: 'true' }, { contract: 'true' }],
  SALARY_BANDS.map(([min, max]) => ({ minimumSalary: String(min), maximumSalary: String(max) })),
];

interface ReedJob {
  jobTitle?: string;
  employerName?: string;
  locationName?: string;
  jobUrl?: string;
  jobDescription?: string;
  date?: string;
  fullTime?: boolean;
  partTime?: boolean;
  minimumSalary?: number;
  maximumSalary?: number;
  currency?: string;
}

interface ReedResponse {
  results?: ReedJob[];
  totalResults?: number;
}

function getReedAuthHeader(apiKey: string): string {
  const token = Buffer.from(`${apiKey}:`).toString('base64');
  return `Basic ${token}`;
}

function mapReedJob(job: ReedJob, keyword: string): NormalizedPortalJob | null {
  const title = String(job?.jobTitle ?? '').trim();
  const sourceUrl = String(job?.jobUrl ?? '').trim();
  if (!title || !sourceUrl) {
    return null;
  }

  const description = String(job?.jobDescription ?? '').trim();
  // Reed lists UK jobs by town alone ("Rye", "Manchester").
  const town = String(job?.locationName ?? '').trim();
  const location = !town ? 'United Kingdom' : /united kingdom|\b(uk|england|scotland|wales|northern ireland)\b/i.test(town) ? town : `${town}, United Kingdom`;
  // Dates come day first: "15/09/2026".
  const [, day, month, year] = String(job?.date ?? '').trim().match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/) ?? [];
  const remote = remoteFromText(title, description, location);

  let type = 'Unknown';
  if (job?.fullTime) {
    type = 'Full-time';
  } else if (job?.partTime) {
    type = 'Part-time';
  }

  const salaryTag =
    Number.isFinite(job?.minimumSalary) || Number.isFinite(job?.maximumSalary)
      ? `Salary ${Number(job?.minimumSalary || 0)}-${Number(job?.maximumSalary || 0)}`
      : '';

  return {
    title,
    company: String(job?.employerName ?? 'Reed Employer').trim() || 'Reed Employer',
    location,
    remote,
    type,
    sourceUrl,
    posted: year ? `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}` : undefined,
    description,
    // Reed states pay per year, or per day/hour for contract and temporary roles, without saying which: a figure under a
    // day at the UK minimum wage (REED_DAY_FLOOR) is an hourly rate (Reed's "£38" for a social worker, "£60 - £70" for a
    // lawyer: of 1,269 such jobs filed as a day's pay, 741 said "per hour" and 23 "per day", 2026-10-08).
    ...postedSalary(salaryFromRange(job?.minimumSalary, job?.maximumSalary, job?.currency || 'GBP',
      Math.max(Number(job?.minimumSalary) || 0, Number(job?.maximumSalary) || 0) < REED_DAY_FLOOR ? ['year', 'hour'] : ['year', 'day', 'hour'])),
    tags: ['Reed', keyword, salaryTag].filter(Boolean),
    meta: metaPairs('employment_type', [job?.fullTime ? 'full-time' : '', job?.partTime ? 'part-time' : '']),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// The search API gives each job's opening lines only (every stored Reed job ended "..."); the API's job details call
// gives the whole description (the owner's "repair missing or truncated summaries", 2026-10-06). Up to
// REED_DETAILS_PER_RUN details are fetched a run and kept 30 days in the HTTP cache, so each run adds the next ones and
// replays the rest.
const REED_DETAILS_URL = 'https://www.reed.co.uk/api/1.0/jobs/';
const DEFAULT_REED_DETAILS_PER_RUN = 20_000;

/** The job's ID, the last part of its address ("https://www.reed.co.uk/jobs/care-assistant/56123456"). */
export function reedJobId(sourceUrl: string): string | null {
  return sourceUrl.match(/\/(\d{5,})(?:[/?#]|$)/)?.[1] ?? null;
}

/** Whether Reed's search cut this description short. */
export function isCutReedDescription(description: string): boolean {
  return /(?:\.\.\.|…)\s*$/.test(description.trim());
}

async function addReedDetails(apiKey: string, byUrl: Map<string, NormalizedPortalJob>): Promise<{ fetched: number; filled: number; stop?: string }> {
  const cap = Number(process.env.REED_DETAILS_PER_RUN ?? DEFAULT_REED_DETAILS_PER_RUN);
  let fetched = 0;
  let filled = 0;
  for (const [sourceUrl, job] of byUrl) {
    if (!isCutReedDescription(String(job.description ?? ''))) continue;
    const id = reedJobId(sourceUrl);
    if (!id) continue;
    if (isScrapeDeadlineReached()) return { fetched, filled, stop: 'deadline' };
    if (fetched >= cap) return { fetched, filled, stop: `${cap} details this run` };
    try {
      const response = await scraperFetch(`${REED_DETAILS_URL}${id}`, {
        method: 'GET',
        signal: AbortSignal.timeout(30_000),
        headers: { Accept: 'application/json', Authorization: getReedAuthHeader(apiKey) },
      }, { cacheScope: cacheScopeForDays(30) });
      if (!response.fromCache) {
        fetched += 1;
        await sleep(Number(process.env.REED_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
      }
      if (!response.ok) continue;
      const description = String(((await response.json()) as ReedJob)?.jobDescription ?? '').trim();
      if (description.length > String(job.description ?? '').length) {
        byUrl.set(sourceUrl, { ...job, description });
        filled += 1;
      }
    } catch (error) {
      if (isRateLimitedScrapeError(error)) return { fetched, filled, stop: 'rate-limited' };
      // One detail failing leaves that job's opening lines.
    }
  }
  return { fetched, filled };
}

async function fetchReedPage(apiKey: string, filters: Record<string, string>, skip: number): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const url = new URL(process.env.REED_API_URL || REED_API_URL);
  for (const [name, value] of Object.entries(filters)) url.searchParams.set(name, value);
  url.searchParams.set('resultsToTake', String(PAGE_SIZE));
  url.searchParams.set('resultsToSkip', String(skip));
  const response = await scraperFetch(url.toString(), {
    method: 'GET',
    signal: AbortSignal.timeout(30_000),
    headers: {
      Accept: 'application/json',
      Authorization: getReedAuthHeader(apiKey),
    },
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (response.status === 401 || response.status === 403) {
    throw new ReedAuthError(`Reed rejected REED_API_KEY (${response.status} ${response.statusText})`);
  }
  if (!response.ok) throw new Error(`Reed search returned ${response.status} ${response.statusText}`);
  if (!response.fromCache) await sleep(Number(process.env.REED_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
  const payload = (await response.json()) as ReedResponse;
  const rows = Array.isArray(payload?.results) ? payload.results : [];
  return {
    jobs: rows.map((row) => mapReedJob(row, 'all')).filter((row): row is NormalizedPortalJob => Boolean(row)),
    total: Number(payload?.totalResults ?? 0),
  };
}

export async function fetchAllReedJobs(): Promise<ScrapedJob[]> {
  const apiKey = String(process.env.REED_API_KEY || '').trim();
  if (!apiKey) {
    scrapeLog.info('[ReedAPI] Skipping: set REED_API_KEY to enable Reed ingestion.');
    return [];
  }

  const byUrl = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;
  const keep = async (jobs: NormalizedPortalJob[]) => {
    const fresh = jobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of jobs) byUrl.set(job.sourceUrl, job);
    if (fresh.length > 0) await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Reed', fresh));
  };
  const page = async (filters: Record<string, string>, skip: number) => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      requests += 1;
      return await fetchReedPage(apiKey, filters, skip);
    } catch (error) {
      if (error instanceof ReedAuthError) throw error;
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[ReedAPI] Failed ${JSON.stringify(filters)} skip=${skip}: ${String(error)}`);
      return null;
    }
  };
  // One query: all of it when it fits the result window, else its slices by the next split.
  const crawl = async (filters: Record<string, string>, depth: number): Promise<void> => {
    const first = await page(filters, 0);
    if (!first) return;
    await keep(first.jobs);
    if (first.total > RESULT_WINDOW && depth < SPLITS.length) {
      for (const slice of SPLITS[depth]) await crawl({ ...filters, ...slice }, depth + 1);
      return;
    }
    for (let skip = PAGE_SIZE; skip < Math.min(first.total, RESULT_WINDOW); skip += PAGE_SIZE) {
      const next = await page(filters, skip);
      if (!next || next.jobs.length === 0) break;
      await keep(next.jobs);
    }
  };

  try {
    await crawl({}, 0);
  } catch (error) {
    if (!(error instanceof ReedAuthError)) throw error;
    scrapeLog.error(`${error.message}; stopping the Reed scrape.`);
  }
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[ReedAPI] ${byUrl.size} job(s) from ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  const details = await addReedDetails(apiKey, byUrl);
  scrapeLog.info(`[ReedAPI] Whole descriptions: ${details.filled} job(s), ${details.fetched} fetched now${details.stop ? ` (stopped: ${details.stop})` : ''}.`);
  return normalizeJobsWithCoordinates('Reed', Array.from(byUrl.values()));
}
