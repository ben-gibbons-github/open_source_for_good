import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, isStreamingScrape, reportScrapeIncomplete, streamedJobs } from '../core/ScrapeRunContext.js';
import { getHostRateLimitRemainingMs, isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isRobotsDisallowedError } from '../core/httpCache/ScraperHttpErrors.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { NUTS_REGION_NAMES } from './EuresNutsNames.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';

// EURES, the EU's job mobility portal, republishes the vacancies of most European public
// employment services: France Travail, VDAB/Forem/Actiris, UWV, AMS, and more (about 2.6
// million in September 2026). Its public search pages 50 jobs at a time and stops at page 200,
// so any query over 10,000 results is split by region, then sector, then schedule, and so on,
// using the counts the API returns for each facet. Countries are crawled least recently finished first
// (cache/eures-progress.json): runs stop at restarts and deadlines, and when they went smallest country first,
// Germany (~662k of EURES's ~1.93M in October 2026) was never reached. Sweden is skipped by default: Platsbanken's own
// CC0 feed covers it. Germany's and Switzerland's services are blocked by their terms
// (SourceCompliance.ts), so their vacancies come through EURES, whose content may be reused with credit.
const SEARCH_URL = 'https://europa.eu/eures/api/jv-searchengine/public/jv-search/search';
const JOB_URL = 'https://europa.eu/eures/portal/jv-se/jv-details/';
const PAGE_SIZE = 50;
const MAX_PAGE = 200;
const RESULT_CAP = PAGE_SIZE * MAX_PAGE;
const DEFAULT_SKIP_COUNTRIES = ['se'];
const PROGRESS_FILE = process.env.EURES_PROGRESS_FILE
  || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../cache/eures-progress.json');

/** When each country's crawl last finished (ms), from PROGRESS_FILE; {} when there is none. */
export function readEuresProgress(file = PROGRESS_FILE): Record<string, number> {
  try {
    const data = JSON.parse(readFileSync(file, 'utf8')) as { finished?: Record<string, number> };
    return data.finished ?? {};
  } catch {
    return {};
  }
}

function writeEuresProgress(finished: Record<string, number>, file = PROGRESS_FILE): void {
  try {
    writeFileSync(file, `${JSON.stringify({ finished }, null, 1)}\n`);
  } catch (error) {
    scrapeLog.warn(`[EURES] Could not save progress: ${String(error)}`);
  }
}

/**
 * The order to crawl countries in: never finished first, then least recently finished; ties smallest first (a run
 * that stops early still covers the most countries).
 */
export function euresCountryOrder(counts: ReadonlyArray<[string, number]>, finished: Record<string, number>): string[] {
  return [...counts]
    .sort((a, b) => (finished[a[0]] ?? 0) - (finished[b[0]] ?? 0) || a[1] - b[1])
    .map(([code]) => code);
}
const DEFAULT_CONCURRENCY = 3;
const REQUEST_DELAY_MS = 300;
// Under load EURES answers some requests with a 400 or an empty or cut-off body; the same page loads
// on a retry a few seconds later.
const PAGE_ATTEMPTS = 4;
const RETRY_DELAY_MS = 3_000;
const MAX_RATE_LIMIT_PAUSES = 6;
const FALLBACK_RATE_LIMIT_WAIT_MS = 60_000;

// Request fields and the facet that lists their values, in the order queries are split.
const SPLITS = [
  { field: 'sectorCodes', facet: 'NACE_CODE' },
  { field: 'positionScheduleCodes', facet: 'POSITION_SCHEDULE' },
  { field: 'positionOfferingCodes', facet: 'POSITION_OFFERING' },
  { field: 'requiredExperienceCodes', facet: 'REQUIRED_EXPERIENCE' },
  { field: 'educationAndQualificationLevelCodes', facet: 'EDUCATION_AND_QUALIFICATION_LEVEL' },
] as const;

// Employer fields that name no employer: placeholders and the job centres that posted the ad.
// France Travail leaves about a third of its ads "Non renseigné"; Austria's AMS says "siehe Beschreibung";
// the Netherlands' UWV names no one. Those ads are kept as "Employer not named" (never AI-audited).
const PLACEHOLDER_EMPLOYER = /^(?:siehe beschreibung|see (?:job )?description|voir (?:la )?description|zie (?:de )?(?:beschrijving|omschrijving)|vedi descrizione|ver descripci[oó]n|non renseign[ée]e?|non communiqu[ée]e?|nicht angegeben|keine angabe|niet (?:vermeld|bekend)|onbekend|no (?:especificad[oa]|disponible)|nie podano|anonimo|confidential|confidentiel|vertraulich|anonym(?:ous)?|entreprise anonyme|n\/?a|unknown|not specified|-+|\.+)$/i;
// Slovenian ads append the street address: "NAME, Zaloška cesta 2 , 1000 LJUBLJANA".
const TRAILING_ADDRESS = /,\s*[^,]*\d[^,]*,\s*\d{4,5}\s+[^,\d]+$/u;
const JOB_CENTRE_EMPLOYER = /\b(?:oficina de treball|servicio p[uú]blico de empleo|powiatowy urz[aą]d pracy|wojew[oó]dzki urz[aą]d pracy|[uú]ř[aá]d pr[aá]ce|arbetsf[oö]rmedlingen|p[oô]le emploi|france travail|arbeitsmarktservice|bundesagentur f[uü]r arbeit)\b/i;

type Filters = Record<string, string[]>;

interface FacetEntry { code?: string; count?: number; childrenList?: FacetEntry[] }
interface EuresJob {
  id?: string;
  title?: string;
  description?: string;
  creationDate?: number;
  locationMap?: Record<string, Array<string | null>>;
  positionScheduleCodes?: string[];
  positionOfferingCode?: string;
  numberOfPosts?: number;
  euresFlag?: boolean;
  employer?: { name?: string | null; organisationSizeCode?: string | null; organisationOwnershipTypeCode?: string | null; sectorCodes?: string[] | null } | null;
  /** The ESCO occupations the employment service filed the ad under (URIs, the first the main one). */
  jobCategoriesCodes?: string[] | null;
}
interface SearchResponse {
  numberRecords?: number;
  jvs?: EuresJob[];
  facets?: Record<string, { facetEntriesList?: FacetEntry[] }>;
}

const countryNames = new Intl.DisplayNames(['en'], { type: 'region' });

function countryName(code: string): string {
  const iso = code.toUpperCase() === 'EL' ? 'GR' : code.toUpperCase() === 'UK' ? 'GB' : code.toUpperCase();
  try {
    return countryNames.of(iso) ?? iso;
  } catch {
    return iso;
  }
}

function formatLocation(locationMap: EuresJob['locationMap']): string {
  const places: string[] = [];
  for (const [country, regions] of Object.entries(locationMap ?? {})) {
    const names = (regions ?? []).map((code) => (code ? NUTS_REGION_NAMES[code.toUpperCase()] : undefined)).filter(Boolean);
    const unique = Array.from(new Set(names));
    if (unique.length === 0) places.push(countryName(country));
    for (const name of unique) places.push(`${name}, ${countryName(country)}`);
  }
  return places.slice(0, 5).join('; ') || 'Unknown';
}

function jobType(job: EuresJob): string {
  const offering = String(job.positionOfferingCode ?? '').toLowerCase();
  if ((job.positionScheduleCodes ?? []).includes('parttime')) return 'Part-time';
  if (offering === 'temporary' || offering === 'seasonal') return 'Temporary';
  if (offering === 'contract') return 'Contract';
  if (offering === 'internship' || offering === 'traineeship') return 'Internship';
  return 'Full-time';
}

const SCHEDULES: Record<string, string> = { fulltime: 'full-time', parttime: 'part-time', flextime: 'flexible hours' };
const OFFERINGS: Record<string, string> = {
  directhire: 'permanent', temporary: 'temporary', temporarytohire: 'temporary to permanent', contracttohire: 'contract to permanent',
  contract: 'contract', seasonal: 'seasonal', selfemployed: 'self-employed', oncall: 'on call', internship: 'internship',
  apprenticeship: 'apprenticeship', traineeship: 'traineeship', volunteer: 'volunteer',
};

function euresMeta(job: EuresJob): JobMetaTag[] {
  const offering = String(job.positionOfferingCode ?? '').toLowerCase();
  const posts = Number(job.numberOfPosts);
  return [
    ...metaPairs('employment_type', (job.positionScheduleCodes ?? []).map((code) => SCHEDULES[code.toLowerCase()] ?? code)),
    ...metaPairs('contract_type', offering ? OFFERINGS[offering] ?? offering : ''),
    ...metaPairs('org_size', job.employer?.organisationSizeCode ?? ''),
    ...metaPairs('ownership', job.employer?.organisationOwnershipTypeCode ?? ''),
    ...metaPairs('nace_sector', job.employer?.sectorCodes ?? []),
    // The occupation the employment service coded (ESCO's id: ".../esco/occupation/<id>"), which pay estimates read
    // (python/world_wages.coded_occupation; experiments/2026-10-06_world_salary_eures_occupations).
    ...metaPairs('esco_occupation', (job.jobCategoriesCodes ?? []).filter((uri) => /\/esco\/occupation\//.test(uri)).map((uri) => uri.split('/').pop())),
    ...(Number.isFinite(posts) && posts > 1 ? metaPairs('openings', String(posts)) : []),
    // The employer takes applicants from other EU countries.
    ...(job.euresFlag ? ['open to EU applicants'] : []),
  ];
}

export function mapEuresJob(job: EuresJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const named = String(job.employer?.name ?? '').replace(TRAILING_ADDRESS, '').replace(/\s+/g, ' ').trim();
  if (!job.id || !title) return null;
  const company = !named || PLACEHOLDER_EMPLOYER.test(named) || JOB_CENTRE_EMPLOYER.test(named) ? UNNAMED_EMPLOYER : named;
  const countries = Object.keys(job.locationMap ?? {});
  return {
    title,
    company,
    location: formatLocation(job.locationMap),
    remote: 'Unknown',
    type: jobType(job),
    sourceUrl: `${JOB_URL}${encodeURIComponent(job.id)}?lang=en`,
    posted: Number.isFinite(job.creationDate) ? new Date(Number(job.creationDate)).toISOString() : undefined,
    description: sanitizeJobDescription(job.description ?? ''),
    tags: ['EURES', ...countries.map((country) => country.toUpperCase())],
    meta: euresMeta(job),
  };
}

function searchBody(filters: Filters, page: number): string {
  return JSON.stringify({
    resultsPerPage: PAGE_SIZE,
    page,
    sortSearch: 'MOST_RECENT',
    keywords: [],
    publicationPeriod: null,
    occupationUris: [],
    skillUris: [],
    requiredExperienceCodes: filters.requiredExperienceCodes ?? [],
    positionScheduleCodes: filters.positionScheduleCodes ?? [],
    sectorCodes: filters.sectorCodes ?? [],
    educationAndQualificationLevelCodes: filters.educationAndQualificationLevelCodes ?? [],
    positionOfferingCodes: filters.positionOfferingCodes ?? [],
    locationCodes: filters.locationCodes ?? [],
    euresFlagCodes: [],
    otherBenefitsCodes: [],
    requiredLanguages: [],
    minNumberPost: null,
    // Part of the cache key, so it must not change between runs (tests set their own).
    sessionId: process.env.EURES_SESSION_ID || 'job-finder-super',
  });
}

/** A whole search page (not an error or a cut-off body), so it can be cached and replayed. */
export function isEuresSearchPage(status: number, bodyText: string): boolean {
  return status === 200 && /^\s*\{/.test(bodyText) && /\}\s*$/.test(bodyText) && bodyText.includes('"numberRecords"');
}

async function fetchSearchPage(filters: Filters, page: number): Promise<{ data: SearchResponse; fromCache: boolean }> {
  for (let attempt = 1; ; attempt += 1) {
    const response = await scraperFetch(SEARCH_URL, {
      method: 'POST',
      signal: AbortSignal.timeout(90_000),
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: searchBody(filters, page),
    // Results shift daily, so pages are refetched once a week (a full crawl is ~25k requests).
    }, { cacheScope: cacheScopeForDays(7), accept: isEuresSearchPage });
    const bodyText = await response.text();
    if (isEuresSearchPage(response.status, bodyText)) {
      return { data: JSON.parse(bodyText) as SearchResponse, fromCache: response.fromCache };
    }
    const problem = response.ok ? `an incomplete page (${bodyText.length} bytes)` : `${response.status} ${response.statusText}`;
    if (attempt >= PAGE_ATTEMPTS) throw new Error(`EURES search returned ${problem} ${attempt} times`);
    await sleep(Number(process.env.EURES_RETRY_DELAY_MS ?? RETRY_DELAY_MS) * 2 ** (attempt - 1));
  }
}

function facetEntries(data: SearchResponse, facet: string): FacetEntry[] {
  return data.facets?.[facet]?.facetEntriesList ?? [];
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

type Task = { kind: 'explore'; filters: Filters; level: number } | { kind: 'page'; filters: Filters; page: number };

export async function fetchAllEuresJobs(): Promise<ScrapedJob[]> {
  const skip = new Set(parseCsvEnv(process.env.EURES_SKIP_COUNTRIES ?? DEFAULT_SKIP_COUNTRIES.join(',')).map((code) => code.toLowerCase()));
  const only = parseCsvEnv(process.env.EURES_COUNTRIES).map((code) => code.toLowerCase());
  const concurrency = Math.max(1, Number(process.env.EURES_CONCURRENCY || DEFAULT_CONCURRENCY));
  // Streaming (the database path) keeps only the URLs: each page's jobs are saved as they come (2026-10-07: holding ~1.6M
  // jobs to the end of the run, three times over with the runner's copies, took the server to 17 GB).
  const streaming = isStreamingScrape();
  const seenUrls = new Set<string>();
  const byUrl = new Map<string, NormalizedPortalJob>();
  const queue: Task[] = [];
  let requests = 0;
  let cappedQueries = 0;
  let rateLimitPauses = 0;
  let pausedUntilMs = 0;
  let stopReason: string | null = null;

  // A request that fails (a network blip: "fetch failed") is asked twice more after a pause; one that still fails leaves its
  // country unfinished, so the next run crawls it first (2026-10-06: blips in the morning's outage cut slices of Germany,
  // which was then marked finished with about a third of its ~662k vacancies stored).
  const failedCountries = new Map<string, number>();
  const retries = Math.max(0, Number(process.env.EURES_RETRIES ?? 2));
  const retryPauseMs = Math.max(0, Number(process.env.EURES_RETRY_PAUSE_MS ?? 5_000));
  const fetchCounted = async (filters: Filters, page: number): Promise<SearchResponse | null> => {
    let attempt = 0;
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
        const result = await fetchSearchPage(filters, page);
        if (!result.fromCache) {
          requests += 1;
          await sleep(REQUEST_DELAY_MS);
        }
        return result.data;
      } catch (error) {
        // A refusal by robots.txt (or a robots.txt we couldn't read, which counts as one for ten minutes) ends the run, so no
        // country counts as finished on slices never read: on 2026-10-05 an unreachable robots.txt refused 10,517
        // requests in a row and Germany was marked finished with most of it unread.
        if (isRobotsDisallowedError(error)) {
          if (!stopReason) scrapeLog.warn(`[EURES] ${String(error)}; stopping this run (the next one picks up where it left off).`);
          stopReason = error.rule === 'robots.txt unreachable' ? 'robots.txt unreachable' : 'robots.txt disallows';
          return null;
        }
        if (!isRateLimitedScrapeError(error)) {
          if (attempt < retries) {
            attempt += 1;
            await sleep(retryPauseMs * attempt);
            continue;
          }
          scrapeLog.warn(`[EURES] Failed ${JSON.stringify(filters)} page=${page}: ${String(error)}`);
          const country = String(filters.locationCodes?.[0] ?? '').slice(0, 2).toLowerCase();
          if (country) failedCountries.set(country, (failedCountries.get(country) ?? 0) + 1);
          return null;
        }
        // Every worker waits out the cooldown together; give up after repeated limits.
        if (Date.now() >= pausedUntilMs) {
          rateLimitPauses += 1;
          if (rateLimitPauses > MAX_RATE_LIMIT_PAUSES) {
            stopReason = 'rate-limited';
            return null;
          }
          const cooldownMs = getHostRateLimitRemainingMs(SEARCH_URL) || FALLBACK_RATE_LIMIT_WAIT_MS;
          scrapeLog.warn(`[EURES] Rate limited; pausing ${Math.round(cooldownMs / 1000)}s (pause ${rateLimitPauses}/${MAX_RATE_LIMIT_PAUSES}).`);
          pausedUntilMs = Date.now() + cooldownMs;
        }
      }
    }
  };

  const keep = async (filters: Filters, page: number, data: SearchResponse): Promise<void> => {
    const pageJobs = (data.jvs ?? []).map(mapEuresJob).filter((job): job is NormalizedPortalJob => job !== null);
    const newJobs = pageJobs.filter((job) => !seenUrls.has(job.sourceUrl));
    for (const job of pageJobs) {
      seenUrls.add(job.sourceUrl);
      if (!streaming) byUrl.set(job.sourceUrl, job);
    }
    recordPageJobCount({
      sourceName: 'EURES',
      query: JSON.stringify(filters),
      page,
      jobsFound: pageJobs.length,
      sourceUrls: pageJobs.map((job) => job.sourceUrl),
    });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('EURES', newJobs));
  };

  const explore = async (filters: Filters, level: number): Promise<void> => {
    const first = await fetchCounted(filters, 1);
    const total = Number(first?.numberRecords ?? 0);
    if (!first || total === 0) return;

    if (total > RESULT_CAP) {
      const children = splitFilters(first, filters, level);
      if (children.length > 0) {
        for (const child of children) push({ kind: 'explore', filters: child, level: level + 1 });
        return;
      }
      cappedQueries += 1;
    }

    await keep(filters, 1, first);
    const pages = Math.min(MAX_PAGE, Math.ceil(total / PAGE_SIZE));
    for (let page = 2; page <= pages; page += 1) push({ kind: 'page', filters, page });
  };

  // Level 0 is a country; level 1 splits it into regions; deeper levels use SPLITS in order.
  const splitFilters = (data: SearchResponse, filters: Filters, level: number): Filters[] => {
    if (level === 0) {
      const country = filters.locationCodes[0];
      const regions = facetEntries(data, 'POSITION_LOCATION').find((entry) => entry.code === country)?.childrenList ?? [];
      const codes = regions.filter((entry) => entry.code && Number(entry.count) > 0).map((entry) => String(entry.code));
      if (codes.length > 0) return codes.map((code) => ({ ...filters, locationCodes: [code] }));
    }
    for (const split of SPLITS.slice(Math.max(0, level - 1))) {
      if (filters[split.field]) continue;
      const codes = facetEntries(data, split.facet).filter((entry) => entry.code && Number(entry.count) > 0).map((entry) => String(entry.code));
      if (codes.length > 1) return codes.map((code) => ({ ...filters, [split.field]: [code] }));
    }
    return [];
  };

  const firstPage = await fetchCounted({}, 1);
  const finished = readEuresProgress();
  const countries = euresCountryOrder(facetEntries(firstPage ?? {}, 'POSITION_LOCATION')
    .filter((entry) => entry.code && entry.code !== 'NS' && Number(entry.count) > 0)
    .map((entry) => [String(entry.code), Number(entry.count)] as [string, number])
    .filter(([code]) => (only.length > 0 ? only.includes(code) : !skip.has(code))), finished);
  // A country is finished when every task it queued (its explores and pages) is done in this run.
  const pending = new Map<string, number>();
  const countryOf = (task: Task) => String(task.filters.locationCodes?.[0] ?? '').slice(0, 2).toLowerCase();
  const push = (task: Task) => {
    pending.set(countryOf(task), (pending.get(countryOf(task)) ?? 0) + 1);
    queue.push(task);
  };
  const done = (task: Task) => {
    const country = countryOf(task);
    const left = (pending.get(country) ?? 1) - 1;
    pending.set(country, left);
    if (left === 0 && !stopReason) {
      const failed = failedCountries.get(country) ?? 0;
      if (failed > 0) {
        scrapeLog.info(`[EURES] ${country.toUpperCase()} done but ${failed} request(s) failed: left unfinished, so the next run crawls it first.`);
        return;
      }
      finished[country] = Date.now();
      writeEuresProgress(finished);
      scrapeLog.info(`[EURES] ${country.toUpperCase()} finished.`);
    }
  };
  for (const country of countries) push({ kind: 'explore', filters: { locationCodes: [country] }, level: 0 });

  let active = 0;
  const worker = async (): Promise<void> => {
    for (;;) {
      if (stopReason) return;
      const task = queue.shift();
      if (!task) {
        // Another worker may still be exploring and about to queue more work.
        if (active === 0) return;
        await sleep(250);
        continue;
      }
      active += 1;
      try {
        if (task.kind === 'explore') {
          await explore(task.filters, task.level);
        } else {
          const data = await fetchCounted(task.filters, task.page);
          if (data) await keep(task.filters, task.page, data);
        }
      } finally {
        active -= 1;
        done(task);
      }
    }
  };
  await Promise.all(Array.from({ length: concurrency }, () => worker()));

  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(
    `[EURES] ${seenUrls.size} job(s) from ${countries.length} countr(ies), ${requests} request(s)` +
    `${cappedQueries > 0 ? `, ${cappedQueries} query(ies) capped at ${RESULT_CAP}` : ''}${stopReason ? ` (stopped: ${stopReason})` : ''}.`,
  );
  return streaming ? streamedJobs(seenUrls.size) : normalizeJobsWithCoordinates('EURES', Array.from(byUrl.values()));
}
