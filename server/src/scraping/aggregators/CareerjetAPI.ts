// DISABLED (Careerjet): do not scrape this source. Why: Careerjet's API serves live searches: each
// call must carry the IP address and browser of the visitor who searched. Storing results in advance
// needs Careerjet's written permission (https://www.careerjet.com/partners/api/). Only re-enable once
// our use meets the API's terms, or with the provider's written permission. It is blocked in
// BLOCKED_SOURCES (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import { createHash } from 'node:crypto';
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { readScrapeCursor, takeRotatingSlice, writeScrapeCursor } from '../core/ScrapeCursorStore.js';
import { getSharedJobTitleKeywords } from '../core/SharedJobTitleKeywords.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { salaryFromRange, type SalaryPeriod } from '../core/SalaryText.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { UNNAMED_EMPLOYER } from '../core/UnnamedEmployer.js';
import { CAREERJET_CONTRACT_VARIANTS, CAREERJET_MARKETS, CAREERJET_REGIONS, DEFAULT_CAREERJET_LOCALES, US_STATES } from './CareerjetMarkets.js';

export { US_STATES } from './CareerjetMarkets.js';

// Careerjet's partner search API (public.api.careerjet.net), with the partner's affiliate id
// (CAREERJET_AFFID) and the referring page it registered (CAREERJET_REFERER); calls without a Referer
// are refused. Careerjet lists ~12M postings across ~45 countries, but a query only reaches its first
// ~1,000 results (deeper pages repeat the first), so a run asks many narrow questions, newest first:
//   - windows: each market as a whole, its regions (CareerjetMarkets.ts) and the places its postings
//     name most often (learned run to run, cache/careerjet-places.json); a window that lists more than
//     one query can reach is asked again per contract type (permanent, contract, temporary, part-time)
//   - in English markets, job title x region pairs (non-tech titles first).
// Both rotate across runs (cursors in cache/scrapeCursors.json). Links are tracking redirects that
// differ per query and position, so a posting is identified by a hash of its locale, title,
// employer, place and date (source_job_id), not by its link.
const API_URL = 'http://public.api.careerjet.net/search';
const PAGE_SIZE = 99;
const MAX_PAGES_PER_QUERY = 10;
const REACHABLE_PER_QUERY = PAGE_SIZE * MAX_PAGES_PER_QUERY;
const DEFAULT_MAX_REQUESTS_PER_RUN = 8_000;
// The rest of the budget goes to job-title queries in English markets.
const WINDOW_BUDGET_SHARE = 0.75;
const REQUEST_DELAY_MS = 300;
const WINDOW_CURSOR = 'careerjet-window';
const KEYWORD_CURSOR = 'careerjet-keyword-region';
const PLACES_KEPT_PER_LOCALE = 2_000;
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_PLACES_FILE = path.resolve(moduleDir, '../../../cache/careerjet-places.json');

const SALARY_PERIODS: Record<string, SalaryPeriod> = { H: 'hour', D: 'day', W: 'week', M: 'month', Y: 'year' };
const CONTRACT_TYPES: Record<string, { type: string; label: string }> = {
  p: { type: 'Full-time', label: 'permanent' }, c: { type: 'Contract', label: 'contract' }, t: { type: 'Temporary', label: 'temporary' },
};

interface CareerjetJob {
  title?: string;
  company?: string;
  locations?: string;
  date?: string;
  description?: string;
  url?: string;
  site?: string;
  salary_min?: string | number;
  salary_max?: string | number;
  salary_type?: string;
  salary_currency_code?: string;
}

interface CareerjetResponse {
  type?: string;
  jobs?: CareerjetJob[];
  hits?: number;
  pages?: number;
  error?: string;
}

export interface CareerjetQuery {
  locale: string;
  location: string;
  keyword: string;
  contracttype?: string;
  contractperiod?: string;
}

type PlaceCounts = Record<string, Record<string, number>>;

function text(value: unknown): string {
  return sanitizeJobDescription(String(value ?? '')).replace(/\s+/g, ' ').trim();
}

/** A stable id for a posting whose links change per request. */
export function careerjetJobId(locale: string, job: CareerjetJob): string {
  const identity = [locale, text(job.title), text(job.company), text(job.locations), String(job.date ?? '').trim()].join('\u0000').toLowerCase();
  return createHash('sha1').update(identity).digest('hex').slice(0, 24);
}

/** What a query's contract filter says about its postings. */
function contractFacts(query: Pick<CareerjetQuery, 'contracttype' | 'contractperiod'> | undefined): { type?: string; meta: JobMetaTag[] } {
  if (query?.contractperiod === 'p') return { type: 'Part-time', meta: [['employment_type', 'part-time']] };
  const contract = query?.contracttype ? CONTRACT_TYPES[query.contracttype] : undefined;
  return contract ? { type: contract.type, meta: [['contract_type', contract.label]] } : { meta: [] };
}

export function mapCareerjetJob(locale: string, job: CareerjetJob, query?: CareerjetQuery): NormalizedPortalJob | null {
  const title = text(job.title);
  const sourceUrl = String(job.url ?? '').trim();
  if (!title || !sourceUrl) return null;
  const country = CAREERJET_MARKETS[locale]?.country ?? '';
  const places = text(job.locations);
  const location = places ? (country && !places.toLowerCase().includes(country.toLowerCase()) ? `${places}, ${country}` : places) : country || 'Unknown';
  const postedMs = Date.parse(String(job.date ?? ''));
  const period = SALARY_PERIODS[String(job.salary_type ?? '').toUpperCase()];
  const salary = period ? salaryFromRange(job.salary_min, job.salary_max, job.salary_currency_code, period) : null;
  const description = text(job.description);
  const facts = contractFacts(query);
  return {
    title,
    company: text(job.company) || UNNAMED_EMPLOYER,
    location,
    remote: /remote|work from home|wfh|télétravail|homeoffice|home office|teletrabajo|リモート/i.test(`${title} ${places}`) ? 'Remote' : 'Unknown',
    type: facts.type ?? (/part[\s-]?time|temps partiel|teilzeit|tiempo parcial|meio período|パート|アルバイト/i.test(`${title} ${description}`) ? 'Part-time' : 'Full-time'),
    sourceUrl,
    sourceJobId: careerjetJobId(locale, job),
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description,
    ...postedSalary(salary),
    // The language tag tells the search index how to read the posting (jobDocument languageHint).
    tags: ['Careerjet', locale.slice(3), locale.slice(0, 2)],
    meta: [...facts.meta, ...metaPairs('via', text(job.site))],
  };
}

/** The place a posting names, as Careerjet writes it ("Austin, TX", "東京都練馬区", "Lyon, Rhône"). */
export function careerjetPlace(locale: string, job: CareerjetJob): string | null {
  const place = text(job.locations).split(/\s*;\s*/)[0] ?? '';
  const country = CAREERJET_MARKETS[locale]?.country ?? '';
  if (!place || place.length > 60 || place.toLowerCase() === country.toLowerCase()) return null;
  return place;
}

/** How many learned places a market is split into, by its size. */
function learnedPlaceCount(locale: string): number {
  const size = CAREERJET_MARKETS[locale]?.size ?? 0;
  return Math.max(10, Math.min(250, Math.round(size / 20_000)));
}

/**
 * Where each market is asked: as a whole, by region, then by its most-named places. Markets are
 * interleaved (one place from each in turn), so every run moves every market forward.
 */
export function careerjetLocations(locales: string[], learned: PlaceCounts): Array<{ locale: string; location: string }> {
  const perMarket = locales.map((locale) => {
    const regions = CAREERJET_REGIONS[locale] ?? [];
    const known = new Set(regions.map((region) => region.toLowerCase()));
    const places = Object.entries(learned[locale] ?? {})
      .filter(([place]) => !known.has(place.toLowerCase()))
      .sort((a, b) => b[1] - a[1])
      .slice(0, learnedPlaceCount(locale))
      .map(([place]) => place);
    return ['', ...regions, ...places].map((location) => ({ locale, location }));
  });
  const longest = Math.max(0, ...perMarket.map((entries) => entries.length));
  return Array.from({ length: longest }, (_, index) => perMarket.flatMap((entries) => (index < entries.length ? [entries[index]] : []))).flat();
}

/** Job title x region pairs for English markets (keywords outermost). */
export function careerjetKeywordQueries(locales: string[], keywords: string[]): CareerjetQuery[] {
  const regions = locales.filter((locale) => locale.startsWith('en_'))
    .flatMap((locale) => (locale === 'en_US' ? US_STATES : ['']).map((location) => ({ locale, location })));
  return keywords.flatMap((keyword) => regions.map((region) => ({ ...region, keyword })));
}

function placesFile(): string {
  return process.env.CAREERJET_PLACES_FILE || DEFAULT_PLACES_FILE;
}

async function readPlaces(): Promise<PlaceCounts> {
  try {
    const parsed = JSON.parse(await readFile(placesFile(), 'utf8')) as PlaceCounts;
    return parsed && typeof parsed === 'object' ? parsed : {};
  } catch {
    return {};
  }
}

async function savePlaces(previous: PlaceCounts, seen: Map<string, Map<string, number>>): Promise<void> {
  const merged: PlaceCounts = { ...previous };
  for (const [locale, counts] of seen) {
    const combined = new Map(Object.entries(merged[locale] ?? {}));
    for (const [place, count] of counts) combined.set(place, (combined.get(place) ?? 0) + count);
    merged[locale] = Object.fromEntries([...combined].sort((a, b) => b[1] - a[1]).slice(0, PLACES_KEPT_PER_LOCALE));
  }
  const file = placesFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(merged), 'utf8');
  await rename(`${file}.tmp`, file);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(affid: string, query: CareerjetQuery, page: number): Promise<{ data: CareerjetResponse; fromCache: boolean }> {
  const params = new URLSearchParams({
    locale_code: query.locale, keywords: query.keyword, location: query.location, sort: 'date', pagesize: String(PAGE_SIZE), page: String(page),
    affid, user_ip: process.env.CAREERJET_USER_IP || '127.0.0.1', user_agent: 'job-finder-super-scraper/1.0',
  });
  if (query.contracttype) params.set('contracttype', query.contracttype);
  if (query.contractperiod) params.set('contractperiod', query.contractperiod);
  const response = await scraperFetch(`${process.env.CAREERJET_API_URL || API_URL}?${params}`, {
    method: 'GET',
    signal: AbortSignal.timeout(45_000),
    headers: { Accept: 'application/json', Referer: process.env.CAREERJET_REFERER || 'https://opensourceforgood.example/' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`Careerjet returned ${response.status} ${response.statusText}`);
  const data = await response.json() as CareerjetResponse;
  if (!response.fromCache) await sleep(Number(process.env.CAREERJET_REQUEST_DELAY_MS ?? REQUEST_DELAY_MS));
  return { data, fromCache: response.fromCache };
}

export async function fetchAllCareerjetJobs(): Promise<ScrapedJob[]> {
  const affid = String(process.env.CAREERJET_AFFID ?? '').trim();
  if (!affid) {
    scrapeLog.info('[Careerjet] CAREERJET_AFFID not set; skipping.');
    return [];
  }
  const configured = parseCsvEnv(process.env.CAREERJET_LOCALES);
  const locales = (configured.length > 0 ? configured : DEFAULT_CAREERJET_LOCALES).filter((locale) => locale in CAREERJET_MARKETS);
  const maxRequests = Math.max(1, Number(process.env.CAREERJET_MAX_REQUESTS_PER_RUN || DEFAULT_MAX_REQUESTS_PER_RUN));
  const windowBudget = Math.round(maxRequests * WINDOW_BUDGET_SHARE);
  const learned = await readPlaces();
  const seenPlaces = new Map<string, Map<string, number>>();

  const byId = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;

  /** Pages through one query; returns how many postings it lists (0 when it failed). */
  const runQuery = async (query: CareerjetQuery, budget: number): Promise<number> => {
    let listed = 0;
    for (let page = 1; page <= MAX_PAGES_PER_QUERY; page += 1) {
      if (requests >= budget) return listed;
      if (isScrapeDeadlineReached()) {
        stopReason = 'deadline';
        return listed;
      }
      let result: { data: CareerjetResponse; fromCache: boolean };
      try {
        result = await fetchPage(affid, query, page);
      } catch (error) {
        if (isRateLimitedScrapeError(error)) stopReason = 'rate-limited';
        else scrapeLog.warn(`[Careerjet] ${query.locale} "${query.keyword}" ${query.location || '(all)'} page ${page} failed: ${String(error)}`);
        return listed;
      }
      if (!result.fromCache) requests += 1;
      if (result.data.type === 'ERROR' || result.data.error) {
        scrapeLog.warn(`[Careerjet] ${result.data.error ?? 'error'}; stopping.`);
        stopReason = 'api error';
        return listed;
      }
      listed = Number(result.data.hits ?? 0);
      const raw = result.data.jobs ?? [];
      const localePlaces = seenPlaces.get(query.locale) ?? new Map<string, number>();
      seenPlaces.set(query.locale, localePlaces);
      const fresh: NormalizedPortalJob[] = [];
      for (const posting of raw) {
        const place = careerjetPlace(query.locale, posting);
        if (place) localePlaces.set(place, (localePlaces.get(place) ?? 0) + 1);
        const job = mapCareerjetJob(query.locale, posting, query);
        if (!job) continue;
        const known = byId.get(job.sourceJobId!);
        if (known) {
          // Seen under another filter: keep what this one adds (contract type, part-time).
          known.meta = [...(known.meta ?? []), ...contractFacts(query).meta];
          continue;
        }
        byId.set(job.sourceJobId!, job);
        fresh.push(job);
      }
      recordPageJobCount({ sourceName: 'Careerjet', query: `${query.locale} ${query.keyword || '(latest)'} ${query.location} ${query.contracttype ?? query.contractperiod ?? ''}`.trim(), page, jobsFound: raw.length, sourceUrls: fresh.map((job) => job.sourceUrl) });
      await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Careerjet', fresh));
      // Past a query's reachable results Careerjet repeats its first page: nothing new means done.
      if (raw.length < PAGE_SIZE || fresh.length === 0 || page >= Number(result.data.pages ?? 0)) return listed;
    }
    return listed;
  };

  // Windows: each place as a whole, then per contract filter when it lists more than one query reaches.
  const locations = careerjetLocations(locales, learned);
  const windowCursor = await readScrapeCursor(WINDOW_CURSOR);
  let windowsDone = 0;
  for (const place of takeRotatingSlice(locations, windowCursor, locations.length)) {
    if (stopReason || requests >= windowBudget) break;
    const listed = await runQuery({ ...place, keyword: '' }, windowBudget);
    if (listed > REACHABLE_PER_QUERY) {
      for (const variant of CAREERJET_CONTRACT_VARIANTS.slice(1)) {
        if (stopReason || requests >= windowBudget) break;
        await runQuery({ ...place, keyword: '', ...variant }, windowBudget);
      }
    }
    if (!stopReason && requests < windowBudget) windowsDone += 1;
  }
  if (locations.length > 0) await writeScrapeCursor(WINDOW_CURSOR, (windowCursor + windowsDone) % locations.length);

  // Job titles in English markets with what's left.
  const keywordQueries = careerjetKeywordQueries(locales, getSharedJobTitleKeywords([]));
  const keywordCursor = await readScrapeCursor(KEYWORD_CURSOR);
  let keywordQueriesDone = 0;
  for (const query of takeRotatingSlice(keywordQueries, keywordCursor, keywordQueries.length)) {
    if (stopReason || requests >= maxRequests) break;
    await runQuery(query, maxRequests);
    if (!stopReason && requests < maxRequests) keywordQueriesDone += 1;
  }
  if (keywordQueries.length > 0) await writeScrapeCursor(KEYWORD_CURSOR, (keywordCursor + keywordQueriesDone) % keywordQueries.length);

  await savePlaces(learned, seenPlaces).catch((error) => scrapeLog.warn(`[Careerjet] Could not save learned places: ${String(error)}`));
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[Careerjet] ${byId.size} job(s) from ${requests} request(s) across ${locales.length} market(s); ${windowsDone} place windows, ${keywordQueriesDone} title queries${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('Careerjet', Array.from(byId.values()));
}
