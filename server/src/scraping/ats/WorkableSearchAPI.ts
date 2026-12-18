import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, getScrapeDeadlineMs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { getHostRateLimitRemainingMs, isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { ALL_SCRAPE_COUNTRY_NAMES } from '../core/SharedCountries.js';
import { US_STATES } from '../aggregators/CareerjetMarkets.js';

// jobs.workable.com is Workable's public job search across every company on Workable
// (about 170,000 jobs in September 2026), 20 per page. The per-company API
// (WorkableAPI.ts) only reaches companies we've discovered and is heavily rate-limited.
const SEARCH_URL = 'https://jobs.workable.com/api/v1/jobs';
// Pages across every slice (the whole catalogue is ~8,500; the United States is walked whole and by state).
const DEFAULT_MAX_PAGES = 15_000;
// The search stops answering about 45,000 results deep (page 2,265 of ~8,500 timed out on every run, 2026-10-06), and it
// takes a location filter (2026-10-07: Germany 3,998 of 170,175; the United States 68,568; California 10,386). So it's walked
// one location at a time: every country, then each US state (the United States alone is past that depth). A job listed in
// two slices is kept once (by its URL); a slice whose pages stop answering ends that slice, not the run.
function searchLocations(): string[] {
  const given = String(process.env.WORKABLE_SEARCH_LOCATIONS ?? '').split('|').map((name) => name.trim()).filter(Boolean);
  return given.length > 0 ? given : [...ALL_SCRAPE_COUNTRY_NAMES, ...US_STATES];
}
// Workable answers 429 after a few hundred requests at ~2/s. Start at <1/s, and after
// each 429 wait out the host cooldown and go slower, up to MAX_RATE_LIMIT_PAUSES times.
const INITIAL_REQUEST_DELAY_MS = 1_200;
const MAX_REQUEST_DELAY_MS = 6_000;
const MAX_RATE_LIMIT_PAUSES = 12;
// A page that times out is asked twice more, after a pause and with longer to answer, before the run ends: one slow page
// had ended every run at page 2,261 of about 8,500 (2026-10-06).
const TIMEOUT_RETRIES = 2;
const TIMEOUT_RETRY_PAUSE_MS = 30_000;
const RETRY_TIMEOUT_MS = 90_000;

function isTimeout(error: unknown): boolean {
  return (error as Error)?.name === 'TimeoutError' || /aborted due to timeout|timed? ?out/i.test(String(error));
}

interface WorkableSearchJob {
  title?: string;
  description?: string;
  requirementsSection?: string;
  benefitsSection?: string;
  employmentType?: string;
  url?: string;
  locations?: string[];
  location?: { city?: string; subregion?: string; countryName?: string };
  created?: string;
  company?: { title?: string; website?: string };
  workplace?: string;
  department?: string;
}

interface WorkableSearchResponse {
  totalSize?: number;
  nextPageToken?: string;
  jobs?: WorkableSearchJob[];
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function formatLocation(job: WorkableSearchJob): string {
  const listed = (job.locations ?? []).map((location) => String(location ?? '').trim()).filter(Boolean);
  if (listed.length > 0) return listed.join('; ');
  const { city, subregion, countryName } = job.location ?? {};
  return [city, subregion, countryName].filter(Boolean).join(', ');
}

function websiteHost(website: unknown): string {
  try {
    return new URL(String(website ?? '').trim()).hostname.replace(/^www\./, '');
  } catch {
    return '';
  }
}

function mapWorkableSearchJob(job: WorkableSearchJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const company = String(job.company?.title ?? '').trim();
  const sourceUrl = String(job.url ?? '').trim();
  if (!title || !company || !sourceUrl) return null;

  const location = formatLocation(job);
  const workplace = String(job.workplace ?? '').toLowerCase();
  return {
    title,
    company,
    location: location || (workplace === 'remote' ? 'Remote' : 'Unknown'),
    remote: workplace === 'remote' ? 'Remote' : workplace === 'hybrid' ? 'Hybrid' : 'Unknown',
    type: String(job.employmentType ?? '').trim() || 'Full-time',
    sourceUrl,
    posted: job.created,
    description: sanitizeJobDescription([job.description, job.requirementsSection, job.benefitsSection].filter(Boolean).join('\n')),
    tags: ['Workable', ...(job.department ? [String(job.department).trim()] : [])].filter(Boolean),
    // The company's own website, as Workable gives it: what tells two same-named employers apart (EmployerRenames.ts).
    meta: metaPairs('company_website', websiteHost(job.company?.website)),
  };
}

async function fetchSearchPage(location: string, pageToken: string | undefined, cacheScope: string, timeoutMs = 30_000): Promise<{ page: WorkableSearchResponse; fromCache: boolean }> {
  const url = new URL(SEARCH_URL);
  url.searchParams.set('query', '');
  url.searchParams.set('location', location);
  if (pageToken) url.searchParams.set('pageToken', pageToken);
  const response = await scraperFetch(url.toString(), {
    method: 'GET',
    signal: AbortSignal.timeout(timeoutMs),
    headers: {
      Accept: 'application/json',
    },
  }, { cacheScope });
  if (!response.ok) {
    throw new Error(`Workable search returned ${response.status} ${response.statusText}`);
  }
  return { page: await response.json() as WorkableSearchResponse, fromCache: response.fromCache };
}

/**
 * Walks the catalogue one location at a time (searchLocations), each page by page. Pages are cached per week, so the scan
 * hits the network at most once a week and a scan cut short resumes from the cache.
 */
export async function fetchAllWorkableSearchJobs(): Promise<ScrapedJob[]> {
  const maxPages = Math.max(1, Number(process.env.WORKABLE_SEARCH_MAX_PAGES || DEFAULT_MAX_PAGES));
  const cacheScope = cacheScopeForDays(7);
  const byUrl = new Map<string, NormalizedPortalJob>();
  const locations = searchLocations();
  let slice = 0;
  let pageToken: string | undefined;
  let pages = 0;
  let networkPages = 0;
  let listed = 0;
  let stopReason: string | null = null;
  const sliceStops: string[] = [];
  let requestDelayMs = INITIAL_REQUEST_DELAY_MS;
  let rateLimitPauses = 0;
  let timeoutRetries = 0;
  const nextSlice = () => {
    slice += 1;
    pageToken = undefined;
    timeoutRetries = 0;
  };

  while (slice < locations.length && pages < maxPages) {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      break;
    }
    const location = locations[slice];
    let result: Awaited<ReturnType<typeof fetchSearchPage>>;
    try {
      result = await fetchSearchPage(location, pageToken, cacheScope, timeoutRetries > 0 ? RETRY_TIMEOUT_MS : 30_000);
    } catch (error) {
      if (isTimeout(error) && timeoutRetries < TIMEOUT_RETRIES && !isScrapeDeadlineReached()) {
        timeoutRetries += 1;
        scrapeLog.warn(`[WorkableSearch] ${location} page after ${pages} timed out; asking again in ${TIMEOUT_RETRY_PAUSE_MS / 1000}s (${timeoutRetries}/${TIMEOUT_RETRIES}).`);
        await sleep(Number(process.env.WORKABLE_SEARCH_RETRY_PAUSE_MS ?? TIMEOUT_RETRY_PAUSE_MS));
        continue;
      }
      if (!isRateLimitedScrapeError(error)) {
        // This slice's pages stopped answering (its depth, or one bad page): the next slice goes on.
        sliceStops.push(`${location}: ${String(error).slice(0, 80)}`);
        nextSlice();
        continue;
      }
      const waitMs = getHostRateLimitRemainingMs(SEARCH_URL) + 5_000;
      const deadlineMs = getScrapeDeadlineMs();
      if (rateLimitPauses >= MAX_RATE_LIMIT_PAUSES || (deadlineMs !== null && Date.now() + waitMs >= deadlineMs)) {
        stopReason = 'rate-limited';
        break;
      }
      rateLimitPauses += 1;
      requestDelayMs = Math.min(MAX_REQUEST_DELAY_MS, requestDelayMs * 2);
      scrapeLog.warn(`[WorkableSearch] rate-limited after ${networkPages} fetched page(s); pausing ${Math.round(waitMs / 1000)}s, then ${requestDelayMs}ms between requests (pause ${rateLimitPauses}/${MAX_RATE_LIMIT_PAUSES}).`);
      await sleep(waitMs);
      continue;
    }
    pages += 1;
    timeoutRetries = 0;
    if (!result.fromCache) {
      networkPages += 1;
      await sleep(requestDelayMs);
    }
    if (!pageToken) listed += Number(result.page.totalSize ?? 0);

    const pageJobs = (result.page.jobs ?? []).map(mapWorkableSearchJob).filter((job): job is NormalizedPortalJob => job !== null);
    const newJobs = pageJobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({
      sourceName: 'WorkableSearch',
      query: location,
      page: pages,
      jobsFound: pageJobs.length,
      sourceUrls: pageJobs.map((job) => job.sourceUrl),
      httpCache: result.fromCache ? 'hit' : 'miss',
    });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('WorkableSearch', newJobs));

    pageToken = result.page.nextPageToken;
    if (!pageToken || (result.page.jobs ?? []).length === 0) nextSlice();
  }

  if (stopReason || (slice < locations.length && pages >= maxPages)) {
    reportScrapeIncomplete(stopReason ?? 'page-budget');
  }
  scrapeLog.info(
    `[WorkableSearch] ${byUrl.size} job(s) from ${Math.min(slice, locations.length)} of ${locations.length} location(s) (${listed} listed across them, ` +
    `with overlaps), ${pages} page(s) (${networkPages} fetched)${stopReason ? ` (stopped: ${stopReason})` : ''}` +
    `${sliceStops.length > 0 ? `; ${sliceStops.length} location(s) cut short (e.g. ${sliceStops[0]})` : ''}.`,
  );
  return normalizeJobsWithCoordinates('WorkableSearch', Array.from(byUrl.values()));
}
