// DISABLED (Idealist): do not scrape this source. Why: idealist.org terms forbid bots and scraping or
// republishing its listings (https://www.idealist.org/en/terms-of-service). Only re-enable with the
// source's written permission, or if its terms change. It is blocked in BLOCKED_SOURCES
// (core/SourceCompliance.ts) since 2026-09-28; see ScrapingPolicy.md.

import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// Idealist (idealist.org): nonprofit and mission-driven jobs and paid internships, mostly in the US.
// Its job search runs on Algolia with a search-only key the page hands every visitor; the settings
// are read from the jobs page on each run. A query returns at most 1,000 hits, so bigger ones are
// split by country, then state, then job type.
const JOBS_PAGE_URL = 'https://www.idealist.org/en/jobs';
const SITE_URL = 'https://www.idealist.org';
const HITS_PER_PAGE = 1000;
const QUERY_LIMIT = 1000;
const SPLIT_FACETS = ['country', 'state', 'jobType', 'locationType'];
const LISTING_TYPES = ['JOB', 'INTERNSHIP'];

interface AlgoliaSettings {
  appId: string;
  apiKey: string;
  indexName: string;
}

interface IdealistHit {
  objectID?: string;
  type?: string;
  name?: string;
  description?: string;
  orgName?: string;
  isPostedAnonymously?: boolean;
  orgType?: string;
  city?: string;
  state?: string;
  country?: string;
  locationType?: string;
  remoteCountry?: string | null;
  published?: number;
  url?: { en?: string };
  jobType?: string[];
  professionalLevel?: string;
  education?: string;
  areasOfFocus?: string[];
  functions?: string[];
  salaryMinimum?: string | null;
  salaryMaximum?: string | null;
  salaryPeriod?: string | null;
  salaryCurrency?: string | null;
  _geoloc?: { lat?: number; lng?: number };
}

interface AlgoliaResult {
  hits?: IdealistHit[];
  nbHits?: number;
  facets?: Record<string, Record<string, number>>;
}

/** The Algolia app, search key and index from the jobs page's settings. */
export function parseIdealistSettings(html: string): AlgoliaSettings | null {
  const block = html.match(/"algolia":\{([^}]*)\}/)?.[1] ?? '';
  const appId = block.match(/"appId":"([A-Z0-9]+)"/)?.[1];
  const apiKey = block.match(/"searchApiKey":"([a-f0-9]+)"/)?.[1];
  const indexName = block.match(/"siteIndexName":"([a-z0-9-]+)"/)?.[1];
  return appId && apiKey && indexName ? { appId, apiKey, indexName } : null;
}

function readable(code: string): string {
  return code.toLowerCase().replace(/_/g, ' ');
}

export function mapIdealistHit(hit: IdealistHit): NormalizedPortalJob | null {
  const title = String(hit.name ?? '').trim();
  const path = hit.url?.en;
  if (!title || !path) return null;
  const remote = hit.locationType === 'REMOTE';
  const place = [hit.city, hit.state, hit.country].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
  const period = salaryPeriodFromLabel(hit.salaryPeriod);
  const types = hit.jobType ?? [];
  return {
    title,
    company: hit.isPostedAnonymously ? 'Employer not named' : String(hit.orgName ?? '').trim() || 'Employer not named',
    location: place || (remote ? `Remote${hit.remoteCountry ? ` (${hit.remoteCountry})` : ''}` : 'Unknown'),
    remote: remote ? 'Remote' : hit.locationType === 'HYBRID' ? 'Hybrid' : 'Unknown',
    type: hit.type === 'INTERNSHIP' ? 'Internship' : types.includes('PART_TIME') ? 'Part-time' : types.includes('TEMPORARY') ? 'Temporary' : types.includes('CONTRACT') ? 'Contract' : 'Full-time',
    sourceUrl: `${SITE_URL}${path}`,
    posted: Number(hit.published) > 0 ? new Date(Number(hit.published) * 1000).toISOString() : undefined,
    description: String(hit.description ?? ''),
    tags: ['Idealist'],
    ...postedSalary(salaryFromRange(hit.salaryMinimum, hit.salaryMaximum, hit.salaryCurrency || 'USD', period ?? ['hour', 'year'])),
    meta: [
      ...metaPairs('sector', hit.orgType ? readable(hit.orgType) : ''),
      ...metaPairs('category', (hit.areasOfFocus ?? []).map(readable)),
      ...metaPairs('department', (hit.functions ?? []).map(readable)),
      ...metaPairs('seniority_from', hit.professionalLevel ? readable(hit.professionalLevel) : ''),
      ...metaPairs('education', hit.education ? readable(hit.education) : ''),
    ],
    ...(Number.isFinite(hit._geoloc?.lat) && Number.isFinite(hit._geoloc?.lng) ? { lat: hit._geoloc?.lat, lon: hit._geoloc?.lng } : {}),
  };
}

async function loadSettings(): Promise<AlgoliaSettings> {
  const response = await scraperFetch(JOBS_PAGE_URL, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, JOBS_PAGE_URL, response.statusText);
  const settings = parseIdealistSettings(await response.text());
  if (!settings) throw new Error('Idealist: no search settings on the jobs page');
  return settings;
}

async function query(settings: AlgoliaSettings, filters: string, facets: string[]): Promise<AlgoliaResult> {
  const url = `https://${settings.appId.toLowerCase()}-dsn.algolia.net/1/indexes/${settings.indexName}/query`;
  const params = new URLSearchParams({ query: '', filters, hitsPerPage: String(HITS_PER_PAGE), page: '0', facets: JSON.stringify(facets), maxValuesPerFacet: '200' });
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: {
      'Content-Type': 'application/json', Accept: 'application/json',
      'X-Algolia-Application-Id': settings.appId, 'X-Algolia-API-Key': settings.apiKey,
    },
    body: JSON.stringify({ params: params.toString() }),
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return response.json() as Promise<AlgoliaResult>;
}

export async function fetchAllIdealistJobs(): Promise<ScrapedJob[]> {
  const settings = await loadSettings();
  const byId = new Map<string, IdealistHit>();
  const walk = async (filters: string, level: number): Promise<void> => {
    if (isScrapeDeadlineReached()) return;
    const facet = SPLIT_FACETS[level];
    const result = await query(settings, filters, facet ? [facet] : []);
    for (const hit of result.hits ?? []) if (hit.objectID) byId.set(hit.objectID, hit);
    if (Number(result.nbHits ?? 0) <= QUERY_LIMIT || !facet) return;
    for (const value of Object.keys(result.facets?.[facet] ?? {})) {
      await walk(`${filters} AND ${facet}:"${value.replace(/"/g, '')}"`, level + 1);
    }
  };
  for (const type of LISTING_TYPES) await walk(`type:${type}`, 0);
  const jobs = Array.from(byId.values()).map(mapIdealistHit).filter((job): job is NormalizedPortalJob => job !== null);
  scrapeLog.info(`[Idealist] ${jobs.length} posting(s).`);
  return normalizeJobsWithCoordinates('Idealist', jobs);
}
