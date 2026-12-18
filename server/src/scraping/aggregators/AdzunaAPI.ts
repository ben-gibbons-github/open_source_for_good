import type { ScrapedJob } from '../core/ScrapedJob.js';
import { remoteFromText } from '../core/remoteFromText.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange } from '../core/SalaryText.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { capKeywords, getSharedJobTitleKeywords } from '../core/SharedJobTitleKeywords.js';
import { ALL_SCRAPE_COUNTRY_CODES } from '../core/SharedCountries.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { readScrapeCursor, takeRotatingSlice, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import {
  isCachedHttpResponse,
  isRateLimitedScrapeError,
  scraperFetch,
  shouldSkipParsingCachedHttpPages,
} from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { recordApiCall, remainingApiCalls, type ApiCallLimits } from '../core/ApiCallLedger.js';

const ADZUNA_API_BASE = 'https://api.adzuna.com/v1/api/jobs';
const DEFAULT_ADZUNA_COUNTRIES = ALL_SCRAPE_COUNTRY_CODES;
const DEFAULT_ADZUNA_KEYWORDS = getSharedJobTitleKeywords([
  'software engineer',
  'data analyst',
  'project manager',
  'operations manager',
  'registered nurse',
]);
const DEFAULT_ADZUNA_MAX_KEYWORDS = 400;
const DEFAULT_ADZUNA_RESULTS_PER_PAGE = 50;
// Adzuna's terms cap a standard key at 25 calls a minute, 250 a day, 1,000 a week and 2,500 a month
// (developer.adzuna.com/docs/terms_of_service); ApiCallLedger keeps count across runs. Higher limits
// come by agreement with Adzuna: set ADZUNA_CALLS_PER_DAY / _WEEK / _MONTH to match.
const DEFAULT_ADZUNA_REQUEST_DELAY_MS = 3_000;
const DEFAULT_ADZUNA_MAX_REQUESTS_PER_RUN = 240;
const ADZUNA_LEDGER = 'adzuna';

function adzunaCallLimits(): ApiCallLimits {
  const limit = (key: string, fallback: number) => Math.max(0, Number(process.env[key] || fallback));
  return { perDay: limit('ADZUNA_CALLS_PER_DAY', 250), perWeek: limit('ADZUNA_CALLS_PER_WEEK', 1_000), perMonth: limit('ADZUNA_CALLS_PER_MONTH', 2_500) };
}
const DEFAULT_ADZUNA_MAX_DAYS_OLD = 7;
const DEFAULT_ADZUNA_BROAD_PAGES_PER_COUNTRY = 3;
const DEFAULT_ADZUNA_KEYWORD_PAGES = 1;
// Countries the Adzuna API serves; other codes 404.
const ADZUNA_SUPPORTED_COUNTRIES = new Set(['gb', 'us', 'at', 'au', 'be', 'br', 'ca', 'ch', 'de', 'es', 'fr', 'in', 'it', 'mx', 'nl', 'nz', 'pl', 'sg', 'za']);
const ADZUNA_KEYWORD_CURSOR = 'adzuna-keyword-country';
const DEFAULT_ADZUNA_RATE_LIMIT_COOLDOWN_MS = 10 * 60 * 1000;
let adzunaCooldownUntilMs = 0;

interface AdzunaPageResult {
  jobs: NormalizedPortalJob[];
  rateLimited: boolean;
  unsupportedCountry: boolean;
  skippedCachedPage: boolean;
  httpCache: 'hit' | 'miss';
  authFailed: boolean;
}

interface AdzunaJob {
  title?: string;
  description?: string;
  redirect_url?: string;
  created?: string;
  contract_type?: string;
  contract_time?: string;
  salary_min?: number | string;
  salary_max?: number | string;
  salary_is_predicted?: number | string;
  company?: {
    display_name?: string;
  };
  location?: {
    display_name?: string;
  };
  category?: {
    label?: string;
  };
}

interface AdzunaResponse {
  results?: AdzunaJob[];
  __CLASS__?: string;
  display?: string;
  exception?: string;
  doc?: string;
}

function isAdzunaAuthFailure(
  payload: AdzunaResponse | null,
  status?: number,
  rawText?: string,
): boolean {
  if (status === 401 || status === 403) {
    return true;
  }
  if (
    payload?.exception === 'AUTH_FAIL' ||
    payload?.display === 'Authorisation failed' ||
    payload?.__CLASS__ === 'Adzuna::API::Response::Exception' ||
    (typeof payload?.display === 'string' && /authoris?ation failed/i.test(payload.display)) ||
    (typeof payload?.exception === 'string' && /auth_fail/i.test(payload.exception))
  ) {
    return true;
  }
  if (rawText && (rawText.includes('AUTH_FAIL') || /authoris?ation failed/i.test(rawText))) {
    return true;
  }
  return false;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function parseRetryAfterMs(value: string | null): number | null {
  if (!value) {
    return null;
  }

  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds > 0) {
    return Math.round(seconds * 1000);
  }

  const retryAfterAt = Date.parse(value);
  if (Number.isFinite(retryAfterAt)) {
    return Math.max(0, retryAfterAt - Date.now());
  }

  return null;
}

function getCooldownMs(response: Response): number {
  const retryAfterMs = parseRetryAfterMs(response.headers.get('retry-after'));
  const envCooldownMs = Number(process.env.ADZUNA_RATE_LIMIT_COOLDOWN_MS || DEFAULT_ADZUNA_RATE_LIMIT_COOLDOWN_MS);
  const fallbackCooldownMs = Math.max(1, envCooldownMs);

  if (retryAfterMs && retryAfterMs > 0) {
    return Math.max(retryAfterMs, fallbackCooldownMs);
  }

  return fallbackCooldownMs;
}

// Adzuna reports pay in the country's currency, per year (contract roles sometimes per day).
const ADZUNA_CURRENCIES: Record<string, string> = {
  gb: 'GBP', us: 'USD', au: 'AUD', ca: 'CAD', nz: 'NZD', in: 'INR', sg: 'SGD', za: 'ZAR', br: 'BRL', mx: 'MXN', pl: 'PLN', ch: 'CHF',
  de: 'EUR', fr: 'EUR', nl: 'EUR', at: 'EUR', it: 'EUR', es: 'EUR', be: 'EUR',
};

function adzunaSalary(job: AdzunaJob, country: string) {
  const currency = ADZUNA_CURRENCIES[country.toLowerCase()];
  if (!currency) return {};
  const salary = salaryFromRange(job.salary_min, job.salary_max, currency, ['year', 'day', 'hour']);
  // Adzuna's own guess when the ad names no pay.
  return postedSalary(salary, String(job.salary_is_predicted ?? '0') === '1' ? 'estimated' : 'posted');
}

function mapAdzunaJob(job: AdzunaJob, keyword: string, country: string): NormalizedPortalJob | null {
  const title = String(job?.title ?? '').trim();
  const sourceUrl = String(job?.redirect_url ?? '').trim();
  if (!title || !sourceUrl) {
    return null;
  }

  const company = String(job?.company?.display_name ?? 'Adzuna Employer').trim() || 'Adzuna Employer';
  const location = String(job?.location?.display_name ?? 'Unknown').trim() || 'Unknown';
  const description = String(job?.description ?? '').trim();
  const remote = remoteFromText(title, description, location);
  const type = [String(job?.contract_time ?? '').trim(), String(job?.contract_type ?? '').trim()].filter(Boolean).join(' / ') || 'Unknown';

  return {
    title,
    company,
    location,
    remote,
    type,
    sourceUrl,
    posted: String(job?.created ?? '').trim() || undefined,
    description,
    ...adzunaSalary(job, country),
    tags: ['Adzuna', country.toUpperCase(), keyword, String(job?.category?.label ?? '').trim()].filter(Boolean),
    meta: [
      ...metaPairs('category', /^unknown$/i.test(String(job?.category?.label ?? '')) ? '' : job?.category?.label ?? ''),
      ...metaPairs('employment_type', String(job?.contract_time ?? '').replace(/_/g, '-')),
      ...metaPairs('contract_type', String(job?.contract_type ?? '').replace(/_/g, ' ')),
    ],
  };
}

async function fetchAdzunaPage(
  appId: string,
  appKey: string,
  country: string,
  keyword: string,
  page: number,
  resultsPerPage: number,
  maxDaysOld: number,
): Promise<AdzunaPageResult> {
  const now = Date.now();
  if (now < adzunaCooldownUntilMs) {
    return { jobs: [], rateLimited: true, unsupportedCountry: false, skippedCachedPage: false, httpCache: 'miss', authFailed: false };
  }

  const url = new URL(`${ADZUNA_API_BASE}/${encodeURIComponent(country)}/search/${page}`);
  url.searchParams.set('app_id', appId);
  url.searchParams.set('app_key', appKey);
  url.searchParams.set('results_per_page', String(resultsPerPage));
  if (keyword) {
    url.searchParams.set('what', keyword);
  }
  // Newest first within the window, so each request returns postings we haven't seen.
  url.searchParams.set('sort_by', 'date');
  url.searchParams.set('max_days_old', String(maxDaysOld));
  url.searchParams.set('content-type', 'application/json');

  try {
    // Sorted by date with a fixed max_days_old, so the same URL returns newer postings
    // each day: scope the cached page to the day (see cacheScopeForDays).
    const response = await scraperFetch(url.toString(), {
      method: 'GET',
      signal: AbortSignal.timeout(25_000),
      headers: {
        Accept: 'application/json',
      },
    }, { cacheScope: cacheScopeForDays(1) });

    const httpCache = response.fromCache ? 'hit' : 'miss';
    const sourceLabel = httpCache === 'hit' ? 'cached' : 'fresh';

    if (!response.ok) {
      if (response.status === 429) {
        const cooldownMs = getCooldownMs(response);
        adzunaCooldownUntilMs = Date.now() + cooldownMs;
        scrapeLog.warn(`[AdzunaAPI] Rate limited by Adzuna; pausing further requests for ${Math.round(cooldownMs / 1000)}s.`);
        return { jobs: [], rateLimited: true, unsupportedCountry: false, skippedCachedPage: false, httpCache, authFailed: false };
      }

      if (response.status === 404) {
        scrapeLog.warn(
          `[AdzunaAPI] Skipping unsupported country code "${country}" (404 from Adzuna).`,
        );
        return { jobs: [], rateLimited: false, unsupportedCountry: true, skippedCachedPage: false, httpCache, authFailed: false };
      }

      const rawText = await response.text().catch(() => '');

      let errPayload: AdzunaResponse | null = null;
      try {
        errPayload = rawText ? (JSON.parse(rawText) as AdzunaResponse) : null;
      } catch {
        errPayload = null;
      }

      if (isAdzunaAuthFailure(errPayload, response.status, rawText)) {
        scrapeLog.warn(
          `[AdzunaAPI] Authorization failed (${sourceLabel} page, country=${country}, keyword="${keyword}", page=${page}): ${errPayload?.display || errPayload?.exception || response.statusText || 'Authorisation failed'}`,
        );
        return { jobs: [], rateLimited: false, unsupportedCountry: false, skippedCachedPage: false, httpCache, authFailed: true };
      }

      throw new Error(`Fetch failed: ${response.status} ${response.statusText}`);
    }

    if (httpCache === 'miss') {
      const requestDelayMs = Math.max(0, Number(process.env.ADZUNA_REQUEST_DELAY_MS || DEFAULT_ADZUNA_REQUEST_DELAY_MS));
      if (requestDelayMs > 0) {
        await sleep(requestDelayMs);
      }
    }

    const rawText = await response.text().catch(() => '');

    let payload: AdzunaResponse | null = null;
    try {
      payload = rawText ? (JSON.parse(rawText) as AdzunaResponse) : null;
    } catch {
      payload = null;
    }

    if (isAdzunaAuthFailure(payload, response.status, rawText)) {
      scrapeLog.warn(
        `[AdzunaAPI] Authorization failed (${sourceLabel} page, country=${country}, keyword="${keyword}", page=${page}): ${payload?.display || payload?.exception || 'Authorisation failed'}`,
      );
      return { jobs: [], rateLimited: false, unsupportedCountry: false, skippedCachedPage: false, httpCache, authFailed: true };
    }

    if (httpCache === 'hit' && shouldSkipParsingCachedHttpPages()) {
      // add some logging here:
      scrapeLog.info(`[AdzunaAPI] Skipping parsing cached page for country=${country} keyword="${keyword}" page=${page} httpCache=${httpCache}`);
      return { jobs: [], rateLimited: false, unsupportedCountry: false, skippedCachedPage: true, httpCache, authFailed: false };
    }

    const rows = Array.isArray(payload?.results) ? payload.results : [];
    // scrapeLog.info(
    //   `[AdzunaAPI] Successful response (${sourceLabel} page, country=${country}, keyword="${keyword}", page=${page}): ${rows.join('\n')} \njob(s).`,
    // );
    return {
      jobs: rows
        .map((row) => mapAdzunaJob(row, keyword || 'latest', country))
        .filter((row): row is NormalizedPortalJob => Boolean(row)),
      rateLimited: false,
      unsupportedCountry: false,
      skippedCachedPage: false,
      httpCache,
      authFailed: false,
    };
  } catch (error) {
    if (isRateLimitedScrapeError(error)) {
      scrapeLog.warn('[AdzunaAPI] Rate limited by Adzuna; stopping the entire Adzuna scrape.');
      return { jobs: [], rateLimited: true, unsupportedCountry: false, skippedCachedPage: false, httpCache: 'miss', authFailed: false };
    }

    scrapeLog.warn(`[AdzunaAPI] Failed country=${country} keyword="${keyword}" page=${page}:`, String(error));
    return { jobs: [], rateLimited: false, unsupportedCountry: false, skippedCachedPage: false, httpCache: 'miss', authFailed: false };
  }
}

interface AdzunaQuery {
  country: string;
  keyword: string;
  pages: number;
}

export async function fetchAllAdzunaJobs(onPageJobs?: (jobs: ScrapedJob[]) => Promise<void>): Promise<ScrapedJob[]> {
  const appId = String(process.env.ADZUNA_APP_ID || '').trim();
  const appKey = String(process.env.ADZUNA_APP_KEY || '').trim();
  if (!appId || !appKey) {
    scrapeLog.info('[AdzunaAPI] Skipping: set ADZUNA_APP_ID and ADZUNA_APP_KEY to enable Adzuna ingestion.');
    return [];
  }

  const countries = parseCsvEnv(process.env.ADZUNA_COUNTRIES);
  const keywords = parseCsvEnv(process.env.ADZUNA_KEYWORDS);
  const usedCountries = (countries.length > 0 ? countries : DEFAULT_ADZUNA_COUNTRIES)
    .map((country) => country.toLowerCase())
    .filter((country) => ADZUNA_SUPPORTED_COUNTRIES.has(country));
  const maxKeywords = Math.max(1, Number(process.env.ADZUNA_MAX_KEYWORDS || DEFAULT_ADZUNA_MAX_KEYWORDS));
  const usedKeywords = capKeywords(keywords.length > 0 ? keywords : DEFAULT_ADZUNA_KEYWORDS, maxKeywords);
  const resultsPerPage = Math.max(10, Math.min(50, Number(process.env.ADZUNA_RESULTS_PER_PAGE || DEFAULT_ADZUNA_RESULTS_PER_PAGE)));
  const allowedCalls = remainingApiCalls(ADZUNA_LEDGER, adzunaCallLimits());
  const maxRequests = Math.min(allowedCalls, Math.max(1, Number(process.env.ADZUNA_MAX_REQUESTS_PER_RUN || DEFAULT_ADZUNA_MAX_REQUESTS_PER_RUN)));
  if (maxRequests === 0) {
    scrapeLog.info('[AdzunaAPI] Skipping this run: the day, week or month call limit in Adzuna\'s terms is used up.');
    return [];
  }
  const maxDaysOld = Math.max(1, Number(process.env.ADZUNA_MAX_DAYS_OLD || DEFAULT_ADZUNA_MAX_DAYS_OLD));
  const broadPages = Math.max(0, Number(process.env.ADZUNA_BROAD_PAGES_PER_COUNTRY ?? DEFAULT_ADZUNA_BROAD_PAGES_PER_COUNTRY));
  const keywordPages = Math.max(1, Number(process.env.ADZUNA_KEYWORD_PAGES || DEFAULT_ADZUNA_KEYWORD_PAGES));

  // 1) The newest postings per country regardless of keyword.
  // 2) A rotating slice of keyword x country pairs; the cursor picks up where the last run stopped.
  const keywordPairs = usedKeywords.flatMap((keyword) => usedCountries.map((country) => ({ country, keyword })));
  const keywordCursor = await readScrapeCursor(ADZUNA_KEYWORD_CURSOR);
  const broadQueries: AdzunaQuery[] = broadPages > 0 ? usedCountries.map((country) => ({ country, keyword: '', pages: broadPages })) : [];
  const keywordQueries: AdzunaQuery[] = takeRotatingSlice(keywordPairs, keywordCursor, maxRequests)
    .map((pair) => ({ ...pair, pages: keywordPages }));

  const normalized: NormalizedPortalJob[] = [];
  const skippedCountries = new Set<string>();
  let requestsUsed = 0;
  let keywordPairsDone = 0;
  let stopReason: string | null = null;

  for (const query of [...broadQueries, ...keywordQueries]) {
    if (stopReason) break;
    if (skippedCountries.has(query.country)) {
      if (query.keyword) keywordPairsDone += 1;
      continue;
    }

    for (let page = 1; page <= query.pages; page += 1) {
      if (requestsUsed >= maxRequests) {
        stopReason = 'request-budget';
        break;
      }
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        break;
      }

      const {
        jobs,
        rateLimited,
        unsupportedCountry,
        skippedCachedPage,
        httpCache,
        authFailed,
      } = await fetchAdzunaPage(appId, appKey, query.country, query.keyword, page, resultsPerPage, maxDaysOld);
      if (httpCache === 'miss') {
        requestsUsed += 1;
        recordApiCall(ADZUNA_LEDGER);
      }
      recordPageJobCount({
        sourceName: 'Adzuna',
        query: `${query.country} keyword=${query.keyword || '(latest)'}`,
        page,
        jobsFound: jobs.length,
        sourceUrls: jobs.map((job) => job.sourceUrl),
        httpCache,
      });

      if (authFailed) {
        stopReason = 'auth-failed';
        break;
      }
      if (rateLimited) {
        stopReason = 'rate-limited';
        break;
      }
      if (unsupportedCountry) {
        skippedCountries.add(query.country);
        break;
      }
      if (skippedCachedPage) {
        continue;
      }
      if (jobs.length === 0) {
        break;
      }

      normalized.push(...jobs);
      const pageJobs = await normalizeJobsWithCoordinates('Adzuna', jobs);
      await emitPartialScrapedJobs(pageJobs);
      if (onPageJobs) {
        await onPageJobs(pageJobs);
      }
      if (jobs.length < resultsPerPage) {
        break;
      }
    }

    if (query.keyword && !stopReason) {
      keywordPairsDone += 1;
    }
  }

  if (keywordPairs.length > 0) {
    await writeScrapeCursor(ADZUNA_KEYWORD_CURSOR, (keywordCursor + keywordPairsDone) % keywordPairs.length);
  }
  if (stopReason && stopReason !== 'request-budget') {
    reportScrapeIncomplete(stopReason);
  }

  const dedup = new Map<string, NormalizedPortalJob>();
  for (const row of normalized) {
    dedup.set(row.sourceUrl, row);
  }

  scrapeLog.info(
    `[AdzunaAPI] ${dedup.size} unique job(s) from ${requestsUsed} API request(s)` +
    ` (max_days_old=${maxDaysOld}, keyword pairs ${keywordPairsDone}/${keywordPairs.length} this run, stop=${stopReason ?? 'completed'}).`,
  );
  return normalizeJobsWithCoordinates('Adzuna', Array.from(dedup.values()));
}
