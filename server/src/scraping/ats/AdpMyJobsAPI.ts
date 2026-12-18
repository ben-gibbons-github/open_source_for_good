import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { prettifyCompanyName } from '../aggregators/MyCareersFutureAPI.js';
import { metaPairs } from '../core/JobMetaTags.js';

// ADP's "MyJobs" career sites (myjobs.adp.com/{site}), used by larger ADP Recruiting employers
// (Pep Boys, Murphy USA, GNC, ...). A site's settings (/public/staffing/v1/career-site/{site}) name
// the employer and its organisation id; the organisation's open requisitions come from my.adp.com,
// 100 per page, each tagged with the career sites it's posted on; each requisition's own page adds its
// description (cached for a month, so later runs only fetch new ones). More sites: lines in
// data/ats-discovery/adp-myjobs.txt (`site` or `site|name`), or ADP_MYJOBS_SITES (which then
// replaces the list).
const SITE_URL = 'https://myjobs.adp.com/public/staffing/v1/career-site/';
const REQUISITIONS_URL = 'https://my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions';
const JOB_URL = 'https://myjobs.adp.com/';
const PAGE_SIZE = 100;
const MAX_PAGES = 200;
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 300;
const DETAIL_CONCURRENCY = 3;
const DETAIL_CACHE_DAYS = 30;

export const DEFAULT_ADP_MYJOBS_SITES = ['pepboyscareers', 'murphyusa', 'gnc'];

export interface AdpMyJobsSite {
  site: string;
  name?: string;
}

interface CareerSite {
  name?: string;
  domain?: string;
  clientName?: string;
  orgoid?: string;
  myJobsToken?: string;
  active?: boolean;
}

interface Requisition {
  reqId?: string;
  jobTitle?: string;
  careerSiteDomains?: string[];
  postDate?: string;
  requisitionLocations?: Array<{
    address?: {
      cityName?: string;
      countrySubdivisionLevel1?: { codeValue?: string };
      country?: { codeValue?: string; longName?: string };
      geoCoordinate?: { latitude?: number; longitude?: number };
    };
    primaryIndicator?: boolean;
  }>;
}

interface RequisitionDetail {
  jobDescription?: string;
  category?: string;
  salaried?: string;
  postingDate?: string;
}

export function parseAdpMyJobsSiteLine(line: string): AdpMyJobsSite | null {
  const [site, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9_-]+$/i.test(site ?? '') ? { site: site.toLowerCase(), ...(name ? { name } : {}) } : null;
}

function getSites(): AdpMyJobsSite[] {
  const parse = (lines: string[]) => lines.map(parseAdpMyJobsSiteLine).filter((site): site is AdpMyJobsSite => site !== null);
  const only = parse(parseCsvEnv(process.env.ADP_MYJOBS_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_ADP_MYJOBS_SITES.map((site) => ({ site })), ...parse(readPlatformDiscoveryLines('adp-myjobs'))];
  return Array.from(new Map(sites.map((site) => [site.site, site])).values());
}

/** The employer a site is for: its brand ("Pep Boys External" -> "Pep Boys"), else the legal name. */
export function adpMyJobsEmployer(site: CareerSite): string {
  const brand = String(site.name ?? '').replace(/\b(?:external|internal|career site|careers?|jobs?|job board|talent community)\b/gi, '').replace(/[\s\-|:]+$/g, '').replace(/\s+/g, ' ').trim();
  const legal = prettifyCompanyName(String(site.clientName ?? '').trim()).replace(/\b(Llc|Usa)\b/g, (word) => word.toUpperCase());
  return brand.length >= 2 ? brand : legal;
}

export function mapAdpMyJobsRequisition(site: string, employer: string, requisition: Requisition, detail: RequisitionDetail = {}): NormalizedPortalJob | null {
  const title = String(requisition.jobTitle ?? '').trim();
  if (!requisition.reqId || !title) return null;
  const places = (requisition.requisitionLocations ?? [])
    .slice().sort((a, b) => Number(Boolean(b.primaryIndicator)) - Number(Boolean(a.primaryIndicator)));
  const labels = Array.from(new Set(places.map((place) => {
    const address = place.address;
    return [address?.cityName, address?.countrySubdivisionLevel1?.codeValue, address?.country?.codeValue === 'USA' ? 'US' : address?.country?.longName]
      .map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
  }).filter(Boolean)));
  const coordinates = places[0]?.address?.geoCoordinate;
  const postedMs = Date.parse(String(detail.postingDate ?? requisition.postDate ?? ''));
  return {
    title,
    company: employer,
    location: labels.slice(0, 3).join('; ') || 'United States',
    remote: /remote/i.test(`${title} ${labels.join(' ')}`) ? 'Remote' : 'Unknown',
    type: /part[\s-]?time|\bPT\b/i.test(title) ? 'Part-time' : 'Full-time',
    sourceUrl: `${JOB_URL}${site}/cx/job-details?reqId=${encodeURIComponent(requisition.reqId)}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: String(detail.jobDescription ?? ''),
    tags: ['ADP'],
    meta: [...metaPairs('category', detail.category ?? ''), ...metaPairs('pay_basis', detail.salaried ?? '')],
    lat: Number.isFinite(coordinates?.latitude) ? coordinates?.latitude : undefined,
    lon: Number.isFinite(coordinates?.longitude) ? coordinates?.longitude : undefined,
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function getJson<T>(url: string, headers: Record<string, string>, days: number): Promise<T> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(45_000),
    // ADP lists requisitions in the request's language: Node's default "Accept-Language: *" gets none.
    headers: { Accept: 'application/json', 'Accept-Language': 'en-US', ...headers },
  }, { cacheScope: cacheScopeForDays(days) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as T;
  if (!response.fromCache) await sleep(DEFAULT_REQUEST_DELAY_MS);
  return data;
}

async function fetchSite(entry: AdpMyJobsSite): Promise<NormalizedPortalJob[]> {
  const settings = await getJson<CareerSite>(`${SITE_URL}${encodeURIComponent(entry.site)}`, {}, 7);
  if (!settings.orgoid || settings.active === false) return [];
  const employer = entry.name ?? adpMyJobsEmployer(settings);
  // The organisation id alone lists its requisitions (the site's session token narrows them to nothing).
  const headers: Record<string, string> = { orgoid: settings.orgoid };
  const rows = new Map<string, Requisition>();
  let total = Infinity;
  for (let page = 0; page < MAX_PAGES && page * PAGE_SIZE < total && !isScrapeDeadlineReached(); page += 1) {
    const data = await getJson<{ count?: number; jobRequisitions?: Requisition[] }>(
      `${REQUISITIONS_URL}?$top=${PAGE_SIZE}&$skip=${page * PAGE_SIZE}&org=${encodeURIComponent(settings.orgoid)}&lang=en-US`, headers, 1);
    total = Number(data.count ?? 0);
    const pageRows = data.jobRequisitions ?? [];
    if (pageRows.length === 0) break;
    for (const row of pageRows) {
      // The organisation's requisitions across its sites: keep the ones posted on this one.
      const domains = row.careerSiteDomains ?? [];
      if (domains.length > 0 && !domains.some((domain) => domain.toLowerCase() === entry.site)) continue;
      if (row.reqId) rows.set(row.reqId, row);
    }
  }
  const queue = Array.from(rows.values());
  const jobs: NormalizedPortalJob[] = [];
  const worker = async () => {
    for (let row = queue.shift(); row; row = queue.shift()) {
      // Past the deadline, or when a page fails, the job still goes in without its description.
      let detail: RequisitionDetail = {};
      if (!isScrapeDeadlineReached()) {
        try {
          const data = await getJson<{ jobRequisitions?: RequisitionDetail[] }>(
            `${REQUISITIONS_URL}/${encodeURIComponent(String(row.reqId))}?lang=en-US`, headers, DETAIL_CACHE_DAYS);
          detail = data.jobRequisitions?.[0] ?? {};
        } catch {
          detail = {};
        }
      }
      const job = mapAdpMyJobsRequisition(entry.site, employer, row, detail);
      if (job) jobs.push(job);
    }
  };
  await Promise.all(Array.from({ length: DETAIL_CONCURRENCY }, worker));
  return jobs;
}

/** A site's first page (without the job pages' descriptions) and the total it reports, for `boards -- check adp-myjobs`. */
export async function fetchAdpMyJobsFirstPage(site: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const settings = await getJson<CareerSite>(`${SITE_URL}${encodeURIComponent(site)}`, {}, 7);
  if (!settings.orgoid || settings.active === false) return { jobs: [], total: 0 };
  const employer = name ?? adpMyJobsEmployer(settings);
  const data = await getJson<{ count?: number; jobRequisitions?: Requisition[] }>(
    `${REQUISITIONS_URL}?$top=${PAGE_SIZE}&$skip=0&org=${encodeURIComponent(settings.orgoid)}&lang=en-US`, { orgoid: settings.orgoid }, 1);
  const rows = (data.jobRequisitions ?? []).filter((row) => {
    const domains = row.careerSiteDomains ?? [];
    return domains.length === 0 || domains.some((domain) => domain.toLowerCase() === site);
  });
  const jobs = rows.map((row) => mapAdpMyJobsRequisition(site, employer, row, {})).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: Number(data.count ?? rows.length) };
}

export async function fetchAllAdpMyJobsJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'AdpMyJobs',
    boards: getSites(),
    describeBoard: (entry) => entry.site,
    concurrency: Number(process.env.ADP_MYJOBS_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.ADP_MYJOBS_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
