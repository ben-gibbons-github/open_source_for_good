import type { ScrapedJob } from '../core/ScrapedJob.js';
import { remoteFromText } from '../core/remoteFromText.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { capKeywords, getSharedJobTitleKeywords } from '../core/SharedJobTitleKeywords.js';
import { capLocations, getGlobalLocationCatalog } from '../core/SharedJobLocations.js';
import { recordScraperUrlTraversal } from '../core/ScrapeDebugTelemetry.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { readScrapeCursor, takeRotatingSlice, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import {
  isCachedHttpResponse,
  isRateLimitedScrapeError,
  scraperFetch,
  shouldSkipParsingCachedHttpPages,
} from '../core/httpCache/ScraperHttpCache.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { scrapeLog } from '../core/ScrapeLog.js';

const JOOBLE_API_BASE = 'https://jooble.org/api';
const DEFAULT_JOOBLE_KEYWORDS = getSharedJobTitleKeywords([
  'software engineer',
  'data analyst',
  'project manager',
  'operations manager',
  'customer service representative',
]);
const DEFAULT_JOOBLE_LOCATIONS = getGlobalLocationCatalog();
const DEFAULT_JOOBLE_MAX_PAGES = 3;
const DEFAULT_JOOBLE_RESULTS_PER_PAGE = 100;
const DEFAULT_JOOBLE_MAX_DAYS_OLD = 7;
const DEFAULT_JOOBLE_MAX_REQUESTS_PER_RUN = 1_000;
const JOOBLE_PAIR_CURSOR = 'jooble-keyword-location';
const DEFAULT_JOOBLE_MAX_KEYWORDS = 1000000;
const DEFAULT_JOOBLE_MAX_LOCATIONS = 150;
const DEFAULT_JOOBLE_RATE_LIMIT_MAX_ATTEMPTS = 10;
const DEFAULT_JOOBLE_RATE_LIMIT_RETRY_DELAY_MS = 10_000;

function getJoobleRateLimitMaxAttempts(): number {
  return Math.max(1, Number(process.env.JOOBLE_RATE_LIMIT_MAX_ATTEMPTS || DEFAULT_JOOBLE_RATE_LIMIT_MAX_ATTEMPTS));
}

function getJoobleRateLimitRetryDelayMs(): number {
  return Math.max(0, Number(process.env.JOOBLE_RATE_LIMIT_RETRY_DELAY_MS ?? DEFAULT_JOOBLE_RATE_LIMIT_RETRY_DELAY_MS));
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

interface JoobleJob {
  title?: string;
  company?: string;
  companyName?: string;
  company_name?: string;
  employer?: string;
  employerName?: string;
  employer_name?: string;
  location?: string;
  type?: string;
  link?: string;
  description?: string;
  content?: string;
  snippet?: string;
  updated?: string;
  salary?: string;
  source?: string;
}

interface JoobleResponse {
  jobs?: JoobleJob[];
}

class HttpStatusError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function getJoobleDescription(job: JoobleJob): string {
  const fullDescription = sanitizeJobDescription(job.description ?? job.content);
  if (fullDescription) {
    return fullDescription;
  }

  return sanitizeJobDescription(job.snippet)
    .replace(/^(?:\s*\.{3}\s*)+/, '')
    .replace(/(?:\s*\.{3}\s*)+$/, '')
    .replace(/(?:\s*\.{3}\s*){2,}/g, ' ... ')
    .trim();
}

function getJoobleCompany(job: JoobleJob): string {
  const candidates = [
    job?.company,
    job?.companyName,
    job?.company_name,
    job?.employer,
    job?.employerName,
    job?.employer_name,
  ];

  for (const candidate of candidates) {
    const value = String(candidate ?? '').trim();
    if (value) {
      return value;
    }
  }

  return 'Jooble Employer';
}

// Only what the API returns: jooble.org's own pages are off limits (its terms forbid bots and copying).
function mapJoobleJob(job: JoobleJob, keyword: string): NormalizedPortalJob | null {
  const title = String(job?.title ?? '').trim();
  const sourceUrl = String(job?.link ?? '').trim();
  if (!title || !sourceUrl) {
    return null;
  }

  const company = getJoobleCompany(job);
  const location = String(job?.location ?? 'Unknown').trim() || 'Unknown';
  const description = getJoobleDescription(job);

  return {
    title,
    company,
    location,
    remote: remoteFromText(title, description, location),
    type: String(job?.type ?? 'Unknown').trim() || 'Unknown',
    sourceUrl,
    posted: String(job?.updated ?? '').trim() || undefined,
    description,
    ...postedSalaryFromText(job.salary, location),
    tags: ['Jooble', keyword],
    meta: metaPairs('via', job.source ?? ''),
  };
}

interface JoobleQueryOptions {
  resultsPerPage: number;
  /** YYYY-MM-DD; Jooble only returns postings created on or after it. */
  createdFrom: string;
}

async function fetchJooblePage(
  apiKey: string,
  keyword: string,
  location: string,
  page: number,
  queryOptions: JoobleQueryOptions,
): Promise<NormalizedPortalJob[] | null> {
  const url = `${JOOBLE_API_BASE}/${encodeURIComponent(apiKey)}`;

  try {
    const response = await scraperFetch(url, {
      method: 'POST',
      signal: AbortSignal.timeout(25_000),
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        keywords: keyword,
        location,
        page,
        ResultOnPage: queryOptions.resultsPerPage,
        datecreatedfrom: queryOptions.createdFrom,
      }),
    });

    if (!response.ok) {
      throw new HttpStatusError(response.status, `Fetch failed: ${response.status} ${response.statusText}`);
    }

    if (shouldSkipParsingCachedHttpPages() && response.fromCache) {
      return null;
    }

    const payload = (await response.json()) as JoobleResponse;
    const rows = Array.isArray(payload?.jobs) ? payload.jobs : [];
    const normalizedRows: NormalizedPortalJob[] = [];
    for (const row of rows) {
      const mappedRow = mapJoobleJob(row, keyword);
      if (mappedRow) {
        normalizedRows.push(mappedRow);
      }
    }

    return normalizedRows;
  } catch (error) {
    if (error instanceof HttpStatusError || isRateLimitedScrapeError(error)) {
      throw error;
    }

    scrapeLog.warn(`[JoobleAPI] Failed keyword="${keyword}" location="${location}" page=${page}:`, String(error));
    return [];
  }
}

function isJoobleRateLimitError(error: unknown): boolean {
  return isRateLimitedScrapeError(error) || (error instanceof HttpStatusError && error.status === 403);
}

// Retries rate-limited pages with a fixed delay before giving up on the whole scrape.
async function fetchJooblePageWithRetry(
  apiKey: string,
  keyword: string,
  location: string,
  page: number,
  queryOptions: JoobleQueryOptions,
): Promise<{ rows: NormalizedPortalJob[] | null; gaveUp: boolean }> {
  const maxAttempts = getJoobleRateLimitMaxAttempts();
  const retryDelayMs = getJoobleRateLimitRetryDelayMs();

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    try {
      const rows = await fetchJooblePage(apiKey, keyword, location, page, queryOptions);
      return { rows, gaveUp: false };
    } catch (error) {
      if (!isJoobleRateLimitError(error)) {
        throw error;
      }

      if (attempt >= maxAttempts) {
        scrapeLog.warn(
          `[JoobleAPI] Rate limited ${attempt} time(s) for keyword="${keyword}" location="${location}" page=${page} — giving up on the entire Jooble scrape.`,
        );
        return { rows: null, gaveUp: true };
      }

      scrapeLog.warn(
        `[JoobleAPI] Rate limited (attempt ${attempt}/${maxAttempts}) for keyword="${keyword}" location="${location}" page=${page}; retrying in ${retryDelayMs / 1000}s.`,
      );
      await sleep(retryDelayMs);
    }
  }

  return { rows: null, gaveUp: true };
}

export async function fetchAllJoobleJobs(): Promise<ScrapedJob[]> {
  const apiKey = String(process.env.JOOBLE_API_KEY || '').trim();
  if (!apiKey) {
    scrapeLog.info('[JoobleAPI] Skipping: set JOOBLE_API_KEY to enable Jooble ingestion.');
    return [];
  }

  const keywords = parseCsvEnv(process.env.JOOBLE_KEYWORDS);
  const locations = parseCsvEnv(process.env.JOOBLE_LOCATIONS);
  const maxKeywords = Math.max(1, Number(process.env.JOOBLE_MAX_KEYWORDS || DEFAULT_JOOBLE_MAX_KEYWORDS));
  const maxLocations = Math.max(1, Number(process.env.JOOBLE_MAX_LOCATIONS || DEFAULT_JOOBLE_MAX_LOCATIONS));
  const usedKeywords = capKeywords(keywords.length > 0 ? keywords : DEFAULT_JOOBLE_KEYWORDS, maxKeywords);
  const usedLocations = capLocations(locations.length > 0 ? locations : DEFAULT_JOOBLE_LOCATIONS, maxLocations);
  const maxPages = Math.max(1, Number(process.env.JOOBLE_MAX_PAGES || DEFAULT_JOOBLE_MAX_PAGES));
  const maxRequests = Math.max(1, Number(process.env.JOOBLE_MAX_REQUESTS_PER_RUN || DEFAULT_JOOBLE_MAX_REQUESTS_PER_RUN));
  const maxDaysOld = Math.max(1, Number(process.env.JOOBLE_MAX_DAYS_OLD || DEFAULT_JOOBLE_MAX_DAYS_OLD));
  const queryOptions: JoobleQueryOptions = {
    resultsPerPage: Math.max(10, Math.min(100, Number(process.env.JOOBLE_RESULTS_PER_PAGE || DEFAULT_JOOBLE_RESULTS_PER_PAGE))),
    createdFrom: new Date(Date.now() - maxDaysOld * 24 * 60 * 60 * 1000).toISOString().slice(0, 10),
  };

  // The keyword x location grid is far larger than one run can cover, so each
  // run continues from where the previous one stopped.
  const pairs = usedKeywords.flatMap((keyword) => usedLocations.map((location) => ({ keyword, location })));
  const pairCursor = await readScrapeCursor(JOOBLE_PAIR_CURSOR);
  const runPairs = takeRotatingSlice(pairs, pairCursor, maxRequests);

  scrapeLog.info(
    `[JoobleAPI] Starting scrape at pair ${pairCursor}/${pairs.length} (${usedKeywords.length} keyword(s) x ${usedLocations.length} location(s)),` +
    ` budget ${maxRequests} request(s), ${queryOptions.resultsPerPage}/page, created since ${queryOptions.createdFrom}.`,
  );

  const normalized: NormalizedPortalJob[] = [];
  const startedAtMs = Date.now();
  let fetchedPages = 0;
  let pairsDone = 0;
  let stopReason = 'completed-run-budget';

  try {
    pairLoop:
    for (const { keyword, location } of runPairs) {
      for (let page = 1; page <= maxPages; page += 1) {
        if (fetchedPages >= maxRequests) {
          stopReason = 'request-budget';
          break pairLoop;
        }
        if (isScrapeDeadlineReached()) {
          stopReason = 'deadline';
          break pairLoop;
        }

        let rows: NormalizedPortalJob[] | null = [];
        try {
          const { rows: fetchedRows, gaveUp } = await fetchJooblePageWithRetry(
            apiKey,
            keyword,
            location,
            page,
            queryOptions,
          );
          if (gaveUp) {
            stopReason = 'rate-limited-403';
            break pairLoop;
          }
          rows = fetchedRows;
        } catch (error) {
          scrapeLog.warn(
            `[JoobleAPI] Failed keyword="${keyword}" location="${location}" page=${page}:`,
            String(error),
          );
          rows = [];
        }

        if (rows === null) {
          // Served from the HTTP cache: no API call spent, and it was stored when first fetched.
          continue;
        }

        fetchedPages += 1;
        if (rows.length > 0) {
          normalized.push(...rows);
          await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Jooble', rows));
        }
        if (rows.length < queryOptions.resultsPerPage) {
          break;
        }
      }
      pairsDone += 1;
    }
  } finally {
    if (pairs.length > 0) {
      await writeScrapeCursor(JOOBLE_PAIR_CURSOR, (pairCursor + pairsDone) % pairs.length);
    }
    if (stopReason === 'deadline' || stopReason === 'rate-limited-403') {
      reportScrapeIncomplete(stopReason);
    }
    recordScraperUrlTraversal({
      sourceName: 'Jooble',
      plannedUrlCount: runPairs.length * maxPages,
      actualUrlCount: fetchedPages,
      stopReason,
    });
  }

  const dedup = new Map<string, NormalizedPortalJob>();
  for (const row of normalized) {
    dedup.set(row.sourceUrl, row);
  }

  const durationMs = Date.now() - startedAtMs;
  scrapeLog.info(
    `[JoobleAPI] Completed scrape: ${normalized.length} raw job(s), ${dedup.size} unique job(s), ${pairsDone} keyword/location pair(s), ${fetchedPages} API request(s), stop=${stopReason}, took ${durationMs}ms.`,
  );

  return normalizeJobsWithCoordinates('Jooble', Array.from(dedup.values()));
}
