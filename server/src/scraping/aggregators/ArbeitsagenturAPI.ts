// DISABLED (Arbeitsagentur): do not scrape this source. Why: arbeitsagentur.de terms forbid robots,
// web spiders and similar tools, and using its interfaces other than as the BA intends; there is no
// official API (https://www.arbeitsagentur.de/nutzungsbedingungen). Only re-enable with the source's
// written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { readScrapeCursor, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';

// Germany's federal employment agency (Bundesagentur für Arbeit) job board API.
// The key is the public one its own apps use (documented at jobsuche.api.bund.dev).
const API_URL = 'https://rest.arbeitsagentur.de/jobboerse/jobsuche-service/pc/v6/jobs';
const API_KEY = 'jobboerse-jobsuche';
const PAGE_SIZE = 100;
// The API refuses paging past 10,000 results per query, so queries are split by state.
const MAX_PAGES_PER_QUERY = 100;
const DEFAULT_DAYS_SINCE_PUBLISHED = 7;
const DEFAULT_MAX_REQUESTS_PER_RUN = 1_200;
const DEFAULT_FULL_CRAWL_MAX_REQUESTS = 16_000;
const DEFAULT_FULL_CRAWL_EVERY_DAYS = 7;
const FULL_CRAWL_CURSOR = 'arbeitsagentur-full-crawl-completed-at';
const DAY_MS = 24 * 60 * 60 * 1000;
const REQUEST_DELAY_MS = 150;
const RESULT_CAP = PAGE_SIZE * MAX_PAGES_PER_QUERY;
// Full crawl: any query over the 10,000-result cap is split by the next dimension.
// Occupational field and state partition the listing; working-time flags can overlap
// (a job may be full- and part-time), which only causes duplicates, removed by URL.
const FULL_CRAWL_SPLITS = ['berufsfeld', 'wo', 'arbeitszeit', 'zeitarbeit'] as const;
// Offer types: 1 jobs (~835k), 4 apprenticeships and dual study (~177k), 34 internships and
// trainee programmes (~14k). Type 1 is the API's default and keeps its original URLs.
const DEFAULT_OFFER_TYPES = ['1', '4', '34'];
const ARBEITSZEIT_VALUES = ['vz', 'tz', 'snw', 'ho', 'mj'];
const GERMAN_STATES = [
  'Baden-Württemberg', 'Bayern', 'Berlin', 'Brandenburg', 'Bremen', 'Hamburg', 'Hessen', 'Mecklenburg-Vorpommern',
  'Niedersachsen', 'Nordrhein-Westfalen', 'Rheinland-Pfalz', 'Saarland', 'Sachsen', 'Sachsen-Anhalt',
  'Schleswig-Holstein', 'Thüringen',
];

interface ArbeitsagenturLocation {
  adresse?: { ort?: string; region?: string; land?: string; plz?: string };
  breite?: number;
  laenge?: number;
}

interface ArbeitsagenturJob {
  stellenangebotsart?: string;
  stellenangebotsTitel?: string;
  hauptberuf?: string;
  alleBerufe?: string[];
  firma?: string;
  referenznummer?: string;
  stellenlokationen?: ArbeitsagenturLocation[];
  datumErsteVeroeffentlichung?: string;
  veroeffentlichungszeitraum?: { von?: string };
  arbeitszeitVollzeit?: boolean;
  arbeitszeitTeilzeitFlexibel?: boolean;
  arbeitszeitTeilzeitVormittag?: boolean;
  arbeitszeitTeilzeitNachmittag?: boolean;
  arbeitszeitTeilzeitAbend?: boolean;
  arbeitszeitSchichtNachtWochenende?: boolean;
  vertragsdauer?: string;
  verguetungsangabe?: string;
  festgehalt?: number;
  quereinstiegGeeignet?: boolean;
  istGeringfuegigeBeschaeftigung?: boolean;
  eintrittszeitraum?: { von?: string };
}

interface ArbeitsagenturResponse {
  ergebnisliste?: ArbeitsagenturJob[];
  maxErgebnisse?: number;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function toTitleCase(value: string): string {
  return value.toLowerCase().replace(/(^|[\s-])(\p{L})/gu, (_match, separator: string, letter: string) => `${separator}${letter.toUpperCase()}`);
}

function describeWorkingTime(job: ArbeitsagenturJob): string {
  const partTime = job.arbeitszeitTeilzeitFlexibel || job.arbeitszeitTeilzeitVormittag
    || job.arbeitszeitTeilzeitNachmittag || job.arbeitszeitTeilzeitAbend;
  if (job.arbeitszeitVollzeit && partTime) return 'Full-time / Part-time';
  if (job.arbeitszeitVollzeit) return 'Full-time';
  if (partTime) return 'Part-time';
  if (job.arbeitszeitSchichtNachtWochenende) return 'Shift work';
  return 'Unknown';
}

const OFFER_KINDS: Record<string, string> = { ARBEIT: 'job', AUSBILDUNG: 'apprenticeship', PRAKTIKUM_TRAINEE: 'internship / trainee', SELBSTAENDIGKEIT: 'self-employment' };

function arbeitsagenturMeta(job: ArbeitsagenturJob, occupations: string[]): JobMetaTag[] {
  return [
    ...metaPairs('employment_type', [
      job.arbeitszeitVollzeit ? 'full-time' : '',
      job.arbeitszeitTeilzeitFlexibel || job.arbeitszeitTeilzeitVormittag || job.arbeitszeitTeilzeitNachmittag || job.arbeitszeitTeilzeitAbend ? 'part-time' : '',
      job.arbeitszeitSchichtNachtWochenende ? 'shifts / nights / weekends' : '',
      job.istGeringfuegigeBeschaeftigung ? 'mini-job' : '',
    ]),
    ...metaPairs('contract_type', job.vertragsdauer === 'UNBEFRISTET' ? 'permanent' : job.vertragsdauer === 'BEFRISTET' ? 'fixed-term' : ''),
    ...metaPairs('category', OFFER_KINDS[String(job.stellenangebotsart ?? '')] ?? ''),
    ...metaPairs('occupation', occupations.slice(0, 5)),
    ...metaPairs('start_date', job.eintrittszeitraum?.von ?? ''),
    ...(job.quereinstiegGeeignet ? ['open to career changers'] : []),
  ];
}

export function mapArbeitsagenturJob(job: ArbeitsagenturJob): NormalizedPortalJob | null {
  const referenceNumber = String(job.referenznummer ?? '').trim();
  const title = String(job.stellenangebotsTitel ?? job.hauptberuf ?? '').trim();
  if (!referenceNumber || !title) return null;

  const primaryLocation = job.stellenlokationen?.[0];
  const address = primaryLocation?.adresse;
  const location = [address?.ort, address?.region ? toTitleCase(address.region) : '', 'Germany']
    .map((part) => String(part ?? '').trim())
    .filter(Boolean)
    .filter((part, index, parts) => parts.indexOf(part) === index)
    .join(', ');
  const workingTime = describeWorkingTime(job);
  const type = job.stellenangebotsart === 'AUSBILDUNG' ? 'Apprenticeship'
    : job.stellenangebotsart === 'PRAKTIKUM_TRAINEE' ? 'Internship'
      : workingTime;
  const isHourly = job.verguetungsangabe === 'STUNDENLOHN';
  const salary = Number(job.festgehalt);
  const hasSalary = Number.isFinite(salary) && salary > 0;
  const occupations = Array.from(new Set([job.hauptberuf, ...(job.alleBerufe ?? [])].map((value) => String(value ?? '').trim()).filter(Boolean)));

  const descriptionParts = [
    occupations.length > 0 ? `Occupation: ${occupations.join(', ')}` : '',
    workingTime !== 'Unknown' ? `Working time: ${workingTime}` : '',
    job.vertragsdauer === 'UNBEFRISTET' ? 'Permanent contract' : job.vertragsdauer === 'BEFRISTET' ? 'Fixed-term contract' : '',
    hasSalary ? `Pay: ${salary} EUR ${isHourly ? 'per hour' : 'per month'}` : '',
    job.quereinstiegGeeignet ? 'Open to career changers' : '',
  ].filter(Boolean);

  return {
    title,
    company: String(job.firma ?? '').trim() || 'Unknown Company',
    location: location || 'Germany',
    remote: 'Unknown',
    type,
    sourceUrl: `https://www.arbeitsagentur.de/jobsuche/jobdetail/${encodeURIComponent(referenceNumber)}`,
    posted: job.datumErsteVeroeffentlichung ?? job.veroeffentlichungszeitraum?.von,
    salaryMin: hasSalary ? salary : undefined,
    salaryMax: hasSalary ? salary : undefined,
    salaryCurrency: hasSalary ? 'EUR' : undefined,
    salaryPeriod: hasSalary ? (isHourly ? 'hour' : 'month') : undefined,
    description: descriptionParts.join('\n'),
    tags: ['Arbeitsagentur', 'DE', ...occupations.slice(0, 3)],
    meta: arbeitsagenturMeta(job, occupations),
    lat: Number.isFinite(primaryLocation?.breite) ? primaryLocation?.breite : undefined,
    lon: Number.isFinite(primaryLocation?.laenge) ? primaryLocation?.laenge : undefined,
  };
}

type QueryFilters = Record<string, string>;

async function fetchArbeitsagenturPage(region: string, page: number, daysSincePublished: number): Promise<{ jobs: ArbeitsagenturJob[]; total: number; fromCache: boolean }> {
  // "Published in the last N days" is the same URL every day: re-read it once a day.
  return fetchArbeitsagenturQueryPage({ veroeffentlichtseit: String(daysSincePublished), wo: region }, page, undefined, cacheScopeForDays(1));
}

async function fetchArbeitsagenturQueryPage(
  filters: QueryFilters,
  page: number,
  facets: string | undefined,
  cacheScope: string,
): Promise<{ jobs: ArbeitsagenturJob[]; total: number; fromCache: boolean; facetCounts: Record<string, number> }> {
  const url = new URL(API_URL);
  url.searchParams.set('angebotsart', '1');
  for (const [key, value] of Object.entries(filters)) url.searchParams.set(key, value);
  if (facets) url.searchParams.set('facetten', facets);
  url.searchParams.set('size', String(PAGE_SIZE));
  url.searchParams.set('page', String(page));

  const response = await scraperFetch(url.toString(), {
    method: 'GET',
    signal: AbortSignal.timeout(30_000),
    headers: { Accept: 'application/json', 'X-API-Key': API_KEY },
  }, { cacheScope });
  if (!response.ok) {
    throw new HttpStatusError(response.status, url.toString(), response.statusText);
  }
  const payload = await response.json() as ArbeitsagenturResponse & { facetten?: Record<string, { counts?: Record<string, number> } | Record<string, number>> };
  const facetCounts: Record<string, number> = {};
  const facet = facets ? payload.facetten?.[facets] : undefined;
  const counts = facet && typeof facet === 'object' && 'counts' in facet ? facet.counts : facet;
  for (const [value, count] of Object.entries((counts ?? {}) as Record<string, number>)) {
    if (Number(count) > 0) facetCounts[value] = Number(count);
  }
  return {
    jobs: Array.isArray(payload.ergebnisliste) ? payload.ergebnisliste : [],
    total: Number(payload.maxErgebnisse ?? 0),
    fromCache: response.fromCache,
    facetCounts,
  };
}

/**
 * Walks every active listing (about 835,000 jobs plus ~190,000 apprenticeships and
 * internships in September 2026). Each query over the
 * 10,000-result cap is split by occupational field, then state, then working time,
 * then temp-agency flag. Pages are cached per week, so a crawl cut short by the
 * deadline resumes quickly on the next run, and a new week's crawl re-reads them.
 */
async function crawlAllArbeitsagenturJobs(): Promise<ScrapedJob[]> {
  const maxRequests = Math.max(1, Number(process.env.ARBEITSAGENTUR_FULL_CRAWL_MAX_REQUESTS || DEFAULT_FULL_CRAWL_MAX_REQUESTS));
  const cacheScope = cacheScopeForDays(7);
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requestsUsed = 0;
  let cappedQueries = 0;
  let stopReason: string | null = null;

  const fetchCounted = async (filters: QueryFilters, page: number, facets?: string) => {
    if (requestsUsed >= maxRequests) {
      stopReason = 'request-budget';
      return null;
    }
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      const result = await fetchArbeitsagenturQueryPage(filters, page, facets, cacheScope);
      if (!result.fromCache) {
        requestsUsed += 1;
        await sleep(REQUEST_DELAY_MS);
      }
      return result;
    } catch (error) {
      scrapeLog.warn(`[Arbeitsagentur] Failed ${JSON.stringify(filters)} page=${page}: ${String(error)}`);
      return undefined;
    }
  };

  const keepPage = async (filters: QueryFilters, page: number, jobs: ArbeitsagenturJob[], fromCache: boolean) => {
    const pageJobs = jobs.map(mapArbeitsagenturJob).filter((job): job is NormalizedPortalJob => job !== null);
    const newJobs = pageJobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({
      sourceName: 'Arbeitsagentur',
      query: Object.entries(filters).map(([key, value]) => `${key}=${value}`).join('&'),
      page,
      jobsFound: pageJobs.length,
      sourceUrls: pageJobs.map((job) => job.sourceUrl),
      httpCache: fromCache ? 'hit' : 'miss',
    });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Arbeitsagentur', newJobs));
  };

  const crawl = async (filters: QueryFilters, splitIndex: number): Promise<void> => {
    if (stopReason) return;
    const dimension = FULL_CRAWL_SPLITS[splitIndex];
    const facet = dimension === 'berufsfeld' ? 'berufsfeld' : undefined;
    const first = await fetchCounted(filters, 1, facet);
    if (!first || first.total === 0) return;

    if (first.total > RESULT_CAP && dimension) {
      const values = dimension === 'berufsfeld' ? Object.keys(first.facetCounts)
        : dimension === 'wo' ? GERMAN_STATES
          : dimension === 'arbeitszeit' ? ARBEITSZEIT_VALUES
            : ['true', 'false'];
      if (values.length > 0) {
        for (const value of values) {
          await crawl({ ...filters, [dimension]: value }, splitIndex + 1);
          if (stopReason) return;
        }
        return;
      }
    }
    if (first.total > RESULT_CAP) cappedQueries += 1;

    await keepPage(filters, 1, first.jobs, first.fromCache);
    for (let page = 2; page <= MAX_PAGES_PER_QUERY && (page - 1) * PAGE_SIZE < first.total; page += 1) {
      const result = await fetchCounted(filters, page);
      if (!result) return;
      await keepPage(filters, page, result.jobs, result.fromCache);
      if (result.jobs.length < PAGE_SIZE) return;
    }
  };

  const offerTypes = parseCsvEnv(process.env.ARBEITSAGENTUR_OFFER_TYPES);
  for (const offerType of offerTypes.length > 0 ? offerTypes : DEFAULT_OFFER_TYPES) {
    await crawl(offerType === '1' ? {} : { angebotsart: offerType }, 0);
    if (stopReason) break;
  }
  if (stopReason) {
    reportScrapeIncomplete(stopReason);
  } else {
    await writeScrapeCursor(FULL_CRAWL_CURSOR, Date.now());
  }
  scrapeLog.info(
    `[Arbeitsagentur] full crawl: ${byUrl.size} job(s) from ${requestsUsed} request(s)` +
    `${cappedQueries ? `, ${cappedQueries} query(s) still over the 10,000 cap` : ''}${stopReason ? ` (stopped: ${stopReason})` : ''}.`,
  );
  return normalizeJobsWithCoordinates('Arbeitsagentur', Array.from(byUrl.values()));
}

/**
 * ARBEITSAGENTUR_MODE: recent (postings from the last few days, by state), full (every
 * listing), or auto (default): a full crawl every ARBEITSAGENTUR_FULL_CRAWL_EVERY_DAYS
 * days, which also re-confirms older postings so they don't age out as stale, and the
 * cheap recent crawl on the other days.
 */
export async function fetchAllArbeitsagenturJobs(): Promise<ScrapedJob[]> {
  const mode = String(process.env.ARBEITSAGENTUR_MODE ?? 'auto').trim().toLowerCase();
  const everyDays = Math.max(1, Number(process.env.ARBEITSAGENTUR_FULL_CRAWL_EVERY_DAYS || DEFAULT_FULL_CRAWL_EVERY_DAYS));
  const lastFullCrawlMs = await readScrapeCursor(FULL_CRAWL_CURSOR);
  if (mode === 'full' || (mode === 'auto' && Date.now() - lastFullCrawlMs >= everyDays * DAY_MS)) {
    return crawlAllArbeitsagenturJobs();
  }
  const regions = parseCsvEnv(process.env.ARBEITSAGENTUR_REGIONS);
  const usedRegions = regions.length > 0 ? regions : GERMAN_STATES;
  const daysSincePublished = Math.max(0, Math.min(100, Number(process.env.ARBEITSAGENTUR_DAYS_SINCE_PUBLISHED ?? DEFAULT_DAYS_SINCE_PUBLISHED)));
  const maxRequests = Math.max(1, Number(process.env.ARBEITSAGENTUR_MAX_REQUESTS_PER_RUN || DEFAULT_MAX_REQUESTS_PER_RUN));
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requestsUsed = 0;
  let stopReason: string | null = null;

  regionLoop:
  for (const region of usedRegions) {
    for (let page = 1; page <= MAX_PAGES_PER_QUERY; page += 1) {
      if (requestsUsed >= maxRequests) {
        stopReason = 'request-budget';
        break regionLoop;
      }
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        break regionLoop;
      }

      let result: Awaited<ReturnType<typeof fetchArbeitsagenturPage>>;
      try {
        result = await fetchArbeitsagenturPage(region, page, daysSincePublished);
      } catch (error) {
        scrapeLog.warn(`[Arbeitsagentur] Failed region=${region} page=${page}: ${String(error)}`);
        break;
      }
      if (!result.fromCache) {
        requestsUsed += 1;
        await sleep(REQUEST_DELAY_MS);
      }

      const pageJobs = result.jobs
        .map(mapArbeitsagenturJob)
        .filter((job): job is NormalizedPortalJob => job !== null);
      for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
      recordPageJobCount({
        sourceName: 'Arbeitsagentur',
        query: `region=${region}`,
        page,
        jobsFound: pageJobs.length,
        sourceUrls: pageJobs.map((job) => job.sourceUrl),
        httpCache: result.fromCache ? 'hit' : 'miss',
      });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Arbeitsagentur', pageJobs));

      if (result.jobs.length < PAGE_SIZE || page * PAGE_SIZE >= result.total) {
        break;
      }
    }
  }

  if (stopReason) {
    reportScrapeIncomplete(stopReason);
  }
  scrapeLog.info(`[Arbeitsagentur] ${byUrl.size} job(s) published in the last ${daysSincePublished} day(s) from ${requestsUsed} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('Arbeitsagentur', Array.from(byUrl.values()));
}
