import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalaryFromText, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// HealthcareSource Position Manager career sites (pm.healthcaresource.com/CS/{client}): symplr's older
// hiring system, still used by hundreds of US hospitals (Crouse, Aultman, CaroMont, Berkshire Health
// Systems...). The site's search posts an Elasticsearch query to /JobseekerSearchAPI/{client}/api/Search
// and gets back postings with title, organisation, address and coordinates (no description); internal-only
// postings are skipped. The host has no robots.txt and the career pages link no terms (symplr publishes
// none for its career sites). Job pages are the site's own: /CS/{client}#/job/{posting id}.
// Sites: `client|name` lines in data/ats-discovery/healthcaresource.txt, or HEALTHCARESOURCE_SITES (which
// then replaces the list).
const BASE_URL = 'https://pm.healthcaresource.com';
const PAGE_SIZE = 100;
const MAX_PAGES = 100;
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 300;
const PAGE_DELAY_MS = 400;
const QUERY = { query: { bool: { must: { match_all: {} } } } };

export interface HealthcareSourceSite {
  client: string;
  name: string;
}

interface HealthcareSourceHit {
  _id?: string;
  _source?: {
    title?: string;
    name?: string;
    datePosted?: string;
    documentId?: string;
    employmentType?: string;
    occupationalCategory?: string;
    workHours?: string;
    hiringOrganization?: { name?: string; subOrganization?: { name?: string } };
    jobLocation?: { address?: { addressLocality?: string; addressRegion?: string }; geoLocation?: { lat?: number; lon?: number } };
    userArea?: { active?: boolean; isInternalOnly?: boolean; shift?: string; salaryRange?: string };
  };
}

export function parseHealthcareSourceSiteLine(line: string): HealthcareSourceSite | null {
  const [client, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9_-]+$/i.test(client ?? '') && name ? { client: client.toLowerCase(), name } : null;
}

function getSites(): HealthcareSourceSite[] {
  const parse = (lines: string[]) => lines.map(parseHealthcareSourceSiteLine).filter((site): site is HealthcareSourceSite => site !== null);
  const only = parse(parseCsvEnv(process.env.HEALTHCARESOURCE_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('healthcaresource'));
  return Array.from(new Map(sites.map((site) => [site.client, site])).values());
}

function employmentType(raw: string): string {
  if (/part/i.test(raw)) return 'Part-time';
  if (/per[\s_-]?diem|prn|temporary|temp\b/i.test(raw)) return 'Temporary';
  if (/contract/i.test(raw)) return 'Contract';
  return 'Full-time';
}

/** A posting as a job; null when it's internal-only, inactive or has no title or id. */
export function mapHealthcareSourceJob(site: HealthcareSourceSite, hit: HealthcareSourceHit): NormalizedPortalJob | null {
  const job = hit._source ?? {};
  const title = String(job.title || job.name || '').trim();
  // "503_19088": the client's number, then the posting's, which the job page's address takes.
  const postingId = String(job.documentId ?? hit._id ?? '').split('_').pop() ?? '';
  if (!title || !/^\d+$/.test(postingId) || job.userArea?.isInternalOnly || job.userArea?.active === false) return null;
  const address = job.jobLocation?.address ?? {};
  const place = [address.addressLocality, address.addressRegion].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
  const location = place ? `${place}, US` : 'Unknown';
  const postedMs = Date.parse(String(job.datePosted ?? ''));
  const geo = job.jobLocation?.geoLocation;
  return {
    title,
    company: site.name,
    location,
    remote: /\bremote\b/i.test(title) ? 'Remote' : 'Unknown',
    type: employmentType(String(job.employmentType ?? '')),
    sourceUrl: `${BASE_URL}/CS/${site.client}#/job/${postingId}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: '',
    tags: ['HealthcareSource'],
    ...postedSalaryFromText(job.userArea?.salaryRange, location),
    meta: [
      ...metaPairs('facility', job.hiringOrganization?.subOrganization?.name ?? ''),
      ...metaPairs('category', job.occupationalCategory ?? ''),
      ...metaPairs('shift', job.userArea?.shift ?? ''),
    ],
    ...(typeof geo?.lat === 'number' && typeof geo?.lon === 'number' ? { lat: geo.lat, lon: geo.lon } : {}),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function searchPage(client: string, from: number, size = PAGE_SIZE): Promise<{ hits: HealthcareSourceHit[]; total: number; fromCache: boolean }> {
  const url = `${BASE_URL}/JobseekerSearchAPI/${encodeURIComponent(client)}/api/Search?size=${size}`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { 'Content-Type': 'application/json; charset=utf-8', Accept: 'application/json' },
    body: JSON.stringify({ ...QUERY, from }),
  // The postings change daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as { hits?: { total?: { value?: number } | number; hits?: HealthcareSourceHit[] } };
  const total = typeof data.hits?.total === 'number' ? data.hits.total : Number(data.hits?.total?.value ?? 0);
  return { hits: data.hits?.hits ?? [], total, fromCache: Boolean(response.fromCache) };
}

async function fetchSite(site: HealthcareSourceSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let total = Infinity;
  for (let page = 0; page < MAX_PAGES && page * PAGE_SIZE < total && !(page > 0 && isScrapeDeadlineReached()); page += 1) {
    const result = await searchPage(site.client, page * PAGE_SIZE);
    total = result.total;
    if (result.hits.length === 0) break;
    for (const hit of result.hits) {
      const job = mapHealthcareSourceJob(site, hit);
      if (job) byUrl.set(job.sourceUrl, job);
    }
    if (!result.fromCache) await sleep(Number(process.env.HEALTHCARESOURCE_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  }
  return Array.from(byUrl.values());
}

/** A site's first page and the total it reports, for `boards -- check healthcaresource`. */
export async function fetchHealthcareSourceFirstPage(client: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const first = await searchPage(client, 0, 50);
  // No name given: the organisation the postings name.
  const jobs = first.hits.flatMap((hit) => {
    const job = mapHealthcareSourceJob({ client, name: name || String(hit._source?.hiringOrganization?.name ?? '').trim() }, hit);
    return job ? [job] : [];
  });
  return { jobs, total: Math.max(first.total, jobs.length) };
}

export async function fetchAllHealthcareSourceJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'HealthcareSource',
    boards: getSites(),
    describeBoard: (site) => site.client,
    concurrency: Number(process.env.HEALTHCARESOURCE_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.HEALTHCARESOURCE_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
