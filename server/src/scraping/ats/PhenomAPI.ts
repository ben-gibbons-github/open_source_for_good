import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, seniorityPairs } from '../core/JobMetaTags.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';

// Phenom career sites (careers.{company}.com/us/en/...) front the hiring of many big retail,
// restaurant, logistics, hospital and bank employers. The site's own search (POST /widgets,
// ddoKey refineSearch) returns up to 500 jobs per request with a short description, but not past
// the 10,000th result, so bigger sites are split by one of its facets (country, state, category).
// Most Phenom sites list jobs from a Workday board, which the Workday scraper reads directly;
// the sites here apply through other systems (Taleo, Avature, Paradox, ...).
// More sites: `host|locale|name` lines in data/ats-discovery/phenom.txt; PHENOM_SITES (same format,
// comma-separated) scrapes just the sites it lists.

export interface PhenomSite {
  host: string;
  /** The site's locale path, e.g. "us/en" or "global/en": job pages live under it. */
  locale: string;
  name: string;
}

export const DEFAULT_PHENOM_SITES: PhenomSite[] = [
  { host: 'careers.dhl.com', locale: 'global/en', name: 'DHL' },
  { host: 'careers.dennys.com', locale: 'global/en', name: "Denny's" },
  { host: 'careers.fiveguys.com', locale: 'us/en', name: 'Five Guys' },
  { host: 'careers.baptisthealth.net', locale: 'us/en', name: 'Baptist Health' },
  { host: 'careers.dukehealth.org', locale: 'us/en', name: 'Duke Health' },
  { host: 'careers.childrensmn.org', locale: 'us/en', name: "Children's Minnesota" },
  { host: 'careers.united.com', locale: 'us/en', name: 'United Airlines' },
];

const PAGE_SIZE = 500;
// The search stops returning jobs once `from + size` reaches 10,000.
const RESULT_WINDOW = 9_999;
const MAX_SPLIT_DEPTH = 3;
const SPLIT_FIELDS = ['country', 'state', 'category', 'city'];
const SPLIT_COVERAGE = [0.995, 0.9];
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 300;
// Countries scraped from their national employment services (as for EURES).
const SKIP_COUNTRIES = new Set(['germany', 'deutschland', 'switzerland', 'schweiz', 'sweden', 'sverige']);

interface PhenomJob {
  jobId?: string;
  title?: string;
  descriptionTeaser?: string;
  city?: string;
  state?: string;
  country?: string;
  cityStateCountry?: string;
  location?: string;
  isMultiLocation?: boolean;
  multi_location_array?: Array<{ location?: string }>;
  latitude?: string | number;
  longitude?: string | number;
  remote?: string;
  type?: string;
  category?: string;
  postedDate?: string;
  subCategory?: string;
  industry?: string;
  department?: string;
  brand?: string;
  payRate?: string;
  postedShift?: string;
  standardHours?: string;
  ml_skills?: string[];
  experienceLevel?: string;
}

interface PhenomSearch {
  totalHits?: number;
  data?: {
    jobs?: PhenomJob[];
    aggregations?: Array<{ field?: string; value?: Record<string, number> }>;
  };
}

type SelectedFields = Record<string, string[]>;

export function parsePhenomSiteLine(line: string): PhenomSite | null {
  const [host, locale, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return host && /^[a-z]+\/[a-z]{2}$/i.test(locale ?? '') && name ? { host: host.toLowerCase(), locale: locale.toLowerCase(), name } : null;
}

function getPhenomSites(): PhenomSite[] {
  const parse = (lines: string[]) => lines.map(parsePhenomSiteLine).filter((site): site is PhenomSite => site !== null);
  const only = parse(parseCsvEnv(process.env.PHENOM_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_PHENOM_SITES, ...parse(readPlatformDiscoveryLines('phenom'))];
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

async function searchPhenom(site: PhenomSite, from: number, size: number, selected: SelectedFields, withCounts: boolean): Promise<PhenomSearch> {
  const [country, lang] = site.locale.split('/');
  const url = `https://${site.host}/widgets`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify({
      lang: `${lang}_${country}`,
      deviceType: 'desktop',
      country,
      pageName: 'search-results',
      ddoKey: 'refineSearch',
      sortBy: '',
      subsearch: '',
      from,
      jobs: true,
      counts: withCounts,
      all_fields: withCounts ? SPLIT_FIELDS : [],
      size,
      clearAll: false,
      jdsource: 'facets',
      isSliderEnable: false,
      pageId: 'page20',
      siteType: 'external',
      keywords: '',
      global: true,
      selected_fields: selected,
    }),
  });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const payload = await response.json() as { refineSearch?: PhenomSearch };
  return payload.refineSearch ?? {};
}

/** The facet to split an over-window search by: one covering (nearly) all its jobs, in the smallest pieces. */
export function choosePhenomSplit(search: PhenomSearch, selected: SelectedFields): { field: string; values: string[] } | null {
  const facets = (search.data?.aggregations ?? [])
    .filter((agg) => agg.field && !(agg.field in selected))
    .map((agg) => {
      const entries = Object.entries(agg.value ?? {}).filter(([, count]) => count > 0);
      return {
        field: String(agg.field),
        values: entries.map(([value]) => value),
        covers: entries.reduce((sum, [, count]) => sum + count, 0),
        largest: Math.max(0, ...entries.map(([, count]) => count)),
      };
    })
    .filter((facet) => facet.values.length > 1);
  const size = Number(search.totalHits ?? 0);
  for (const coverage of SPLIT_COVERAGE) {
    const [best] = facets
      .filter((facet) => facet.covers >= size * coverage && facet.largest < size)
      .sort((a, b) => a.largest - b.largest || a.values.length - b.values.length);
    if (best) return best;
  }
  return null;
}

function toCoordinate(value: unknown): number | undefined {
  const number = typeof value === 'number' ? value : Number.parseFloat(String(value ?? ''));
  return Number.isFinite(number) && number !== 0 ? number : undefined;
}

export function mapPhenomJob(site: PhenomSite, job: PhenomJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  const jobId = String(job.jobId ?? '').trim();
  if (!title || !jobId) return null;
  const country = String(job.country ?? '').trim();
  if (SKIP_COUNTRIES.has(country.toLowerCase())) return null;
  const places = Array.from(new Set((job.multi_location_array ?? []).map((place) => String(place.location ?? '').trim()).filter(Boolean)));
  // Several places share the job's one country: "A; B; United States of America".
  const location = places.length > 1
    ? [...places, country].filter(Boolean).join('; ')
    : String(job.cityStateCountry || [job.city, job.state, country].filter(Boolean).join(', ') || job.location || 'Unknown').trim();
  const remote = String(job.remote ?? '');
  const slug = title.replace(/[^A-Za-z0-9]+/g, '-').replace(/^-|-$/g, '');
  const postedMs = Date.parse(String(job.postedDate ?? ''));
  return {
    title,
    company: site.name,
    location,
    remote: /remote/i.test(remote) ? 'Remote' : /hybrid/i.test(remote) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(String(job.type ?? '')) ? 'Part-time' : 'Full-time',
    sourceUrl: `https://${site.host}/${site.locale}/job/${encodeURIComponent(jobId)}/${slug}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: sanitizeJobDescription(job.descriptionTeaser ?? ''),
    tags: ['Phenom', ...(job.category ? [job.category] : [])],
    ...postedSalaryFromText(job.payRate, location),
    meta: [
      ...seniorityPairs(job.experienceLevel ?? ''),
      ...metaPairs('employment_type', job.type ?? ''),
      ...metaPairs('category', [job.category ?? '', job.subCategory ?? '']),
      ...metaPairs('industry', job.industry ?? ''),
      ...metaPairs('department', job.department ?? ''),
      ...metaPairs('brand', job.brand ?? ''),
      ...metaPairs('shift', job.postedShift ?? ''),
      ...metaPairs('hours_per_week', String(job.standardHours ?? '').replace(/\s*hr$/i, '')),
      // Phenom's own skill extraction from the posting.
      ...metaPairs('skill', (job.ml_skills ?? []).slice(0, 30)),
    ],
    lat: toCoordinate(job.latitude),
    lon: toCoordinate(job.longitude),
  };
}

async function fetchPhenomSearch(site: PhenomSite, selected: SelectedFields, depth: number, byUrl: Map<string, NormalizedPortalJob>): Promise<void> {
  const first = await searchPhenom(site, 0, PAGE_SIZE, selected, true);
  const total = Number(first.totalHits ?? 0);
  if (total > RESULT_WINDOW && depth < MAX_SPLIT_DEPTH) {
    const split = choosePhenomSplit(first, selected);
    if (split) {
      for (const value of split.values) {
        if (isScrapeDeadlineReached()) return;
        await fetchPhenomSearch(site, { ...selected, [split.field]: [value] }, depth + 1, byUrl);
      }
      return;
    }
  }
  const keep = (jobs: PhenomJob[] | undefined) => {
    for (const job of jobs ?? []) {
      const mapped = mapPhenomJob(site, job);
      if (mapped) byUrl.set(mapped.sourceUrl, mapped);
    }
  };
  keep(first.data?.jobs);
  for (let from = PAGE_SIZE; from < Math.min(total, RESULT_WINDOW) && !isScrapeDeadlineReached(); from += PAGE_SIZE) {
    const page = await searchPhenom(site, from, Math.min(PAGE_SIZE, RESULT_WINDOW - from), selected, false);
    if ((page.data?.jobs ?? []).length === 0) break;
    keep(page.data?.jobs);
  }
}

/**
 * A site's first page, the total it reports and the addresses its jobs apply through (`boards -- check phenom`: most Phenom
 * sites front a Workday board, which the Workday scraper reads directly).
 */
export async function fetchPhenomFirstPage(host: string, locale: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number; applyUrls: string[] }> {
  const site: PhenomSite = { host, locale, name: name ?? '' };
  const first = await searchPhenom(site, 0, 50, {}, false);
  const raw = first.data?.jobs ?? [];
  const jobs = raw.map((job) => mapPhenomJob(site, job)).filter((job): job is NormalizedPortalJob => job !== null);
  const applyUrls = raw.map((job) => String((job as { applyUrl?: unknown }).applyUrl ?? '').trim()).filter((url) => /^https?:\/\//i.test(url));
  return { jobs, total: Number(first.totalHits ?? jobs.length), applyUrls };
}

async function fetchPhenomSite(site: PhenomSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  await fetchPhenomSearch(site, {}, 0, byUrl);
  return Array.from(byUrl.values());
}

export async function fetchAllPhenomJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Phenom',
    boards: getPhenomSites(),
    describeBoard: (site) => site.host,
    concurrency: Number(process.env.PHENOM_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.PHENOM_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchPhenomSite,
  });
}
