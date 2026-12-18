import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs, type JobMetaTag } from '../core/JobMetaTags.js';
import { normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { recordPageJobCount } from '../core/ScrapeDebugTelemetry.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { emitPartialScrapedJobs, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { scrapeLog } from '../core/ScrapeLog.js';

// Platsbanken is the Swedish Public Employment Service's job board (about 44,000 ads in
// September 2026), read through JobTech's open JobSearch API, no key needed. A query can
// only page through 2,100 results, so bigger ones are split by region, then occupation
// field, then municipality, using the API's own facet counts. (The one-shot JobStream
// snapshot is ~200 MB and streamed too slowly to finish.)
const SEARCH_URL = 'https://jobsearch.api.jobtechdev.se/search';
const PAGE_SIZE = 100;
const MAX_OFFSET = 2_000;
const RESULT_CAP = MAX_OFFSET + PAGE_SIZE;
const SPLITS = [['region', 'region'], ['occupation-field', 'occupation-field'], ['municipality', 'municipality']] as const;
const REQUEST_DELAY_MS = 200;

interface PlatsbankenAd {
  id?: string;
  webpage_url?: string;
  headline?: string;
  publication_date?: string;
  removed?: boolean;
  description?: { text?: string };
  employer?: { name?: string; workplace?: string };
  workplace_address?: { municipality?: string; region?: string; country?: string; coordinates?: number[] };
  working_hours_type?: { label?: string };
  employment_type?: { label?: string };
  occupation?: { label?: string };
  occupation_group?: { label?: string };
  occupation_field?: { label?: string };
  number_of_vacancies?: number;
  salary_type?: { label?: string };
  salary_description?: string | null;
  experience_required?: boolean;
  duration?: { label?: string };
  workplace_model?: { label?: string };
  scope_of_work?: { min?: number | null; max?: number | null };
  driving_license?: Array<{ label?: string }> | null;
  must_have?: PlatsbankenRequirements;
  nice_to_have?: PlatsbankenRequirements;
}

interface PlatsbankenRequirements {
  skills?: Array<{ label?: string }>;
  languages?: Array<{ label?: string }>;
  work_experiences?: Array<{ label?: string }>;
  education?: Array<{ label?: string }>;
}

const labels = (items: Array<{ label?: string }> | null | undefined): string[] => (items ?? []).map((item) => String(item?.label ?? ''));

function platsbankenMeta(ad: PlatsbankenAd): JobMetaTag[] {
  const scope = ad.scope_of_work;
  const openings = Number(ad.number_of_vacancies);
  return [
    ...metaPairs('employment_type', [ad.working_hours_type?.label ?? '', ad.employment_type?.label ?? '']),
    ...metaPairs('contract_length', ad.duration?.label ?? ''),
    ...metaPairs('workplace_type', ad.workplace_model?.label ?? ''),
    ...metaPairs('workload', scope && (scope.min || scope.max) ? `${scope.min ?? 0}-${scope.max ?? 100}%` : ''),
    ...metaPairs('sector', ad.occupation_field?.label ?? ''),
    ...metaPairs('category', ad.occupation_group?.label ?? ''),
    ...metaPairs('occupation', ad.occupation?.label ?? ''),
    ...metaPairs('skill', [...labels(ad.must_have?.skills), ...labels(ad.nice_to_have?.skills)]),
    ...metaPairs('language', [...labels(ad.must_have?.languages), ...labels(ad.nice_to_have?.languages)]),
    ...metaPairs('education', [...labels(ad.must_have?.education), ...labels(ad.nice_to_have?.education)]),
    ...metaPairs('experience_in', [...labels(ad.must_have?.work_experiences), ...labels(ad.nice_to_have?.work_experiences)]),
    ...metaPairs('driving_license', labels(ad.driving_license)),
    ...metaPairs('pay_type', ad.salary_type?.label ?? ''),
    ...(Number.isFinite(openings) && openings > 1 ? metaPairs('openings', String(openings)) : []),
    ...(ad.experience_required === false ? ['no experience required'] : []),
  ];
}

function mapPlatsbankenAd(ad: PlatsbankenAd): NormalizedPortalJob | null {
  const title = String(ad.headline ?? '').trim();
  const company = String(ad.employer?.name ?? ad.employer?.workplace ?? '').trim();
  const sourceUrl = String(ad.webpage_url ?? '').trim() || (ad.id ? `https://arbetsformedlingen.se/platsbanken/annonser/${ad.id}` : '');
  if (ad.removed || !title || !company || !sourceUrl) return null;

  const address = ad.workplace_address ?? {};
  const [lon, lat] = Array.isArray(address.coordinates) ? address.coordinates.map(Number) : [];
  const hours = String(ad.working_hours_type?.label ?? '').toLowerCase();
  return {
    title,
    company,
    location: [address.municipality, address.region, address.country || 'Sweden'].filter(Boolean).join(', '),
    remote: 'Unknown',
    type: hours.startsWith('deltid') ? 'Part-time' : 'Full-time',
    sourceUrl,
    posted: ad.publication_date,
    description: sanitizeJobDescription([ad.description?.text ?? '', ad.salary_description ? `Lön: ${ad.salary_description}` : ''].filter(Boolean).join('\n\n')),
    tags: ['Platsbanken', 'SE', ...(ad.occupation?.label ? [ad.occupation.label] : [])],
    meta: platsbankenMeta(ad),
    lat: Number.isFinite(lat) && lat !== 0 ? lat : undefined,
    lon: Number.isFinite(lon) && lon !== 0 ? lon : undefined,
  };
}

type Filters = Record<string, string>;

interface SearchResponse {
  total?: { value?: number };
  hits?: PlatsbankenAd[];
  stats?: Array<{ type?: string; values?: Array<{ concept_id?: string; count?: number }> }>;
}

async function search(filters: Filters, offset: number, statsType?: string): Promise<{ page: SearchResponse; fromCache: boolean }> {
  const url = new URL(SEARCH_URL);
  for (const [key, value] of Object.entries(filters)) url.searchParams.set(key, value);
  url.searchParams.set('offset', String(offset));
  url.searchParams.set('limit', String(PAGE_SIZE));
  if (statsType) {
    url.searchParams.set('stats', statsType);
    // The API allows at most 30 facet values: enough for regions and occupation fields (21
    // each) and nearly all jobs within one region's municipalities.
    url.searchParams.set('stats.limit', '30');
  }
  const response = await scraperFetch(url.toString(), {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new Error(`JobSearch returned ${response.status} ${response.statusText}`);
  return { page: await response.json() as SearchResponse, fromCache: response.fromCache };
}

export async function fetchAllPlatsbankenJobs(): Promise<ScrapedJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let requests = 0;
  let stopReason: string | null = null;

  const fetchCounted = async (filters: Filters, offset: number, statsType?: string) => {
    if (isScrapeDeadlineReached()) {
      stopReason = 'deadline';
      return null;
    }
    try {
      const result = await search(filters, offset, statsType);
      if (!result.fromCache) {
        requests += 1;
        await new Promise((resolve) => setTimeout(resolve, REQUEST_DELAY_MS));
      }
      return result.page;
    } catch (error) {
      scrapeLog.warn(`[Platsbanken] Failed ${JSON.stringify(filters)} offset=${offset}: ${String(error)}`);
      return null;
    }
  };

  const keep = async (filters: Filters, offset: number, ads: PlatsbankenAd[]) => {
    const pageJobs = ads.map(mapPlatsbankenAd).filter((job): job is NormalizedPortalJob => job !== null);
    const newJobs = pageJobs.filter((job) => !byUrl.has(job.sourceUrl));
    for (const job of pageJobs) byUrl.set(job.sourceUrl, job);
    recordPageJobCount({
      sourceName: 'Platsbanken',
      query: JSON.stringify(filters),
      page: offset / PAGE_SIZE + 1,
      jobsFound: pageJobs.length,
      sourceUrls: pageJobs.map((job) => job.sourceUrl),
    });
    await emitPartialScrapedJobs(await normalizeJobsWithCoordinates('Platsbanken', newJobs));
  };

  const crawl = async (filters: Filters, level: number): Promise<void> => {
    if (stopReason) return;
    const split = SPLITS[level];
    const first = await fetchCounted(filters, 0, split?.[1]);
    const total = Number(first?.total?.value ?? 0);
    if (!first || total === 0) return;
    if (total > RESULT_CAP && split) {
      const values = (first.stats?.find((stat) => stat.type === split[1])?.values ?? []).filter((value) => value.concept_id && Number(value.count) > 0);
      if (values.length > 0) {
        for (const value of values) {
          await crawl({ ...filters, [split[0]]: String(value.concept_id) }, level + 1);
          if (stopReason) return;
        }
        return;
      }
    }
    await keep(filters, 0, first.hits ?? []);
    for (let offset = PAGE_SIZE; offset <= MAX_OFFSET && offset < total; offset += PAGE_SIZE) {
      const page = await fetchCounted(filters, offset);
      if (!page || (page.hits ?? []).length === 0) return;
      await keep(filters, offset, page.hits ?? []);
    }
  };

  await crawl({}, 0);
  if (stopReason) reportScrapeIncomplete(stopReason);
  scrapeLog.info(`[Platsbanken] ${byUrl.size} job(s) from ${requests} request(s)${stopReason ? ` (stopped: ${stopReason})` : ''}.`);
  return normalizeJobsWithCoordinates('Platsbanken', Array.from(byUrl.values()));
}
