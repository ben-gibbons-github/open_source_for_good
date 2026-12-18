// DISABLED (JobBank): do not scrape this source. Why: jobbank.gc.ca terms forbid any script, robot,
// spider, web crawler or screen scraper (its monthly open-data files are the licensed route)
// (https://www.jobbank.gc.ca/termsofuseemployer). Only re-enable with the source's written permission,
// or if its terms change. It is blocked in BLOCKED_SOURCES (core/SourceCompliance.ts) since
// 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// Job Bank is the Government of Canada's job board (about 68,000 postings in September 2026).
// Its search page lists 25 postings per page and accepts a plain page number, so the whole listing
// is read page by page. Result cards carry title, employer, location, salary and date, but not the
// full description (that would take a request per posting).
const SEARCH_URL = 'https://www.jobbank.gc.ca/jobsearch/jobsearch';
const JOB_URL = 'https://www.jobbank.gc.ca/jobsearch/jobposting/';
const PAGE_SIZE = 25;
const MAX_PAGES = 6_000;
// Job Bank stalls requests that come faster than about one a second (a few quick ones, then minutes of
// hanging), so pages are read one at a time with a pause between; a stalled page is retried once after
// a minute's rest.
const CONCURRENCY = 1;
const REQUEST_DELAY_MS = 1_500;
const REQUEST_TIMEOUT_MS = 30_000;
const STALL_PAUSE_MS = 60_000;
const PROVINCES: Record<string, string> = {
  AB: 'AB', BC: 'BC', MB: 'MB', NB: 'NB', NL: 'NL', NS: 'NS', NT: 'NT', NU: 'NU', ON: 'ON', PE: 'PE', QC: 'QC', SK: 'SK', YT: 'YT',
};

function text(html: string | undefined): string {
  return sanitizeJobDescription(html ?? '');
}

/** "Nepean (ON)" -> "Nepean, ON, Canada". */
function formatLocation(raw: string): string {
  const match = raw.match(/^(.*?)\s*\(([A-Z]{2})\)\s*$/);
  if (match && PROVINCES[match[2]]) return `${match[1].trim()}, ${match[2]}, Canada`;
  return raw ? `${raw}, Canada` : 'Canada';
}

export function parseJobBankPage(html: string): { jobs: NormalizedPortalJob[]; total: number } {
  const total = Number(html.match(/([\d,]+)\s+job postings/)?.[1]?.replace(/,/g, '') ?? 0);
  const jobs: NormalizedPortalJob[] = [];
  for (const article of html.split(/<article id="article-/).slice(1)) {
    const id = article.match(/^(\d+)"/)?.[1];
    const rawTitle = text(article.match(/<span class="noctitle">([\s\S]*?)<\/span>/)?.[1]);
    // Job Bank writes occupation titles in lower case ("nurse practitioner").
    const title = rawTitle === rawTitle.toLowerCase() ? rawTitle.replace(/(^|[\s/(-])(\p{L})/gu, (_m, sep: string, ch: string) => `${sep}${ch.toUpperCase()}`) : rawTitle;
    const company = text(article.match(/<li class="business">([\s\S]*?)<\/li>/)?.[1]);
    if (!id || !title || !company) continue;
    const location = text(article.match(/<li class="location">([\s\S]*?)<\/li>/)?.[1]).replace(/^Location\s+/i, '');
    const posted = text(article.match(/<li class="date">([\s\S]*?)<\/li>/)?.[1]);
    const salary = text(article.match(/<li class="salary">([\s\S]*?)<\/li>/)?.[1]);
    const workplace = text(article.match(/<span class="telework">([\s\S]*?)<\/span>/)?.[1]);
    const postedMs = Date.parse(posted);
    jobs.push({
      title,
      company,
      location: formatLocation(location),
      remote: /remote/i.test(workplace) ? 'Remote' : /hybrid/i.test(workplace) ? 'Hybrid' : 'Unknown',
      type: /part[\s-]?time/i.test(`${title} ${salary}`) ? 'Part-time' : 'Full-time',
      sourceUrl: `${JOB_URL}${id}`,
      posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
      description: [salary, workplace ? `Work arrangement: ${workplace}` : ''].filter(Boolean).join('. '),
      ...postedSalaryFromText(salary.replace(/^salary:?\s*/i, ''), 'Canada'),
      tags: ['JobBank', 'CA'],
      meta: metaPairs('workplace_type', workplace),
    });
  }
  return { jobs, total };
}

async function fetchPage(page: number): Promise<{ html: string; fromCache: boolean }> {
  const url = `${process.env.JOB_BANK_SEARCH_URL || SEARCH_URL}?sort=D&page=${page}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    headers: { Accept: 'text/html' },
  // Newest first, so pages shift daily: re-read them once a day.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`Job Bank search returned ${response.status} ${response.statusText}`);
  return { html: await response.text(), fromCache: response.fromCache };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchAllJobBankJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;

  const readPage = async (page: number): Promise<{ jobs: NormalizedPortalJob[]; total: number } | null> => {
    if (stopReason) return null;
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      let result: { html: string; fromCache: boolean };
      try {
        result = await fetchPage(page);
      } catch (error) {
        if (isRateLimitedScrapeError(error)) throw error;
        await sleep(Number(process.env.JOB_BANK_STALL_PAUSE_MS ?? STALL_PAUSE_MS));
        result = await fetchPage(page);
      }
      const { html, fromCache } = result;
      if (!fromCache) {
        requests += 1;
        await sleep(Number(process.env.JOB_BANK_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
      }
      const parsed = parseJobBankPage(html);
      const newJobs = parsed.jobs.filter((job) => !byUrl.has(job.sourceUrl));
      for (const job of parsed.jobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({ sourceName: 'JobBank', query: 'sort=D', page, jobsFound: parsed.jobs.length, sourceUrls: parsed.jobs.map((job) => job.sourceUrl) });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('JobBank', newJobs));
      return parsed;
    } catch (error) {
      if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
      else scrapeLog.warn(`[JobBank] Failed page=${page}: ${String(error)}`);
      return null;
    }
  };

  const first = await readPage(1);
  const pages = Math.min(MAX_PAGES, Math.ceil((first?.total ?? 0) / PAGE_SIZE));
  let next = 2;
  await Promise.all(Array.from({ length: Number(process.env.JOB_BANK_CONCURRENCY || CONCURRENCY) }, async () => {
    while (!stopReason && next <= pages) await readPage(next++);
  }));

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[JobBank] ${byUrl.size} job(s) from ${pages} page(s), ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('JobBank', Array.from(byUrl.values()));
}
