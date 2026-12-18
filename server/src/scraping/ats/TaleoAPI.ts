import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// Oracle Taleo career sections ({tenant}.taleo.net) of hospitals, trucking, distribution and
// public employers. Their job board search (POST /careersection/rest/jobboard/searchjobs) lists 25
// postings per page for a "portal" number found on the career section page; many tenants answer the
// standard one. Rows carry title, places and date. Postings open at
// /careersection/jobdetail.ftl?job={number}. More sites: `tenant|portal|name` lines in
// data/ats-discovery/taleo.txt, or TALEO_SITES (which then replaces the list).

export interface TaleoSite {
  tenant: string;
  portal: string;
  name: string;
}

export const STANDARD_PORTAL = '101430233';

export const DEFAULT_TALEO_SITES: TaleoSite[] = [
  { tenant: 'schneider', portal: STANDARD_PORTAL, name: 'Schneider' },
  { tenant: 'aa224', portal: STANDARD_PORTAL, name: 'McLane Company' },
  { tenant: 'utsw', portal: STANDARD_PORTAL, name: 'UT Southwestern Medical Center' },
  { tenant: 'tgh', portal: STANDARD_PORTAL, name: 'Tampa General Hospital' },
  { tenant: 'drhorton', portal: STANDARD_PORTAL, name: 'D.R. Horton' },
  { tenant: 'memorialcare', portal: STANDARD_PORTAL, name: 'MemorialCare' },
  { tenant: 'albertahs', portal: STANDARD_PORTAL, name: 'Alberta Health Services' },
  { tenant: 'textron', portal: '8140753014', name: 'Textron' },
  { tenant: 'valero', portal: STANDARD_PORTAL, name: 'Valero' },
  { tenant: 'hdr', portal: STANDARD_PORTAL, name: 'HDR' },
  { tenant: 'ga', portal: STANDARD_PORTAL, name: 'State of Georgia' },
  { tenant: 'cookcountyil', portal: STANDARD_PORTAL, name: 'Cook County' },
  { tenant: 'baptisthlth', portal: STANDARD_PORTAL, name: 'Baptist Health South Florida' },
  { tenant: 'bswhealth', portal: STANDARD_PORTAL, name: 'Baylor Scott & White Health' },
  { tenant: 'childrensmn', portal: STANDARD_PORTAL, name: "Children's Minnesota" },
  { tenant: 'texashealth', portal: '12100020897', name: 'Texas Health Resources' },
  { tenant: 'unifirst', portal: '8100120321', name: 'UniFirst' },
  { tenant: 'cpsk12il', portal: '4140430395', name: 'Chicago Public Schools' },
  { tenant: 'aa080', portal: '8116760768', name: 'School District of Philadelphia' },
  { tenant: 'aa142', portal: '8116760768', name: 'Dallas ISD' },
];

const PAGE_SIZE = 25;
const MAX_PAGES = 800;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 250;

interface TaleoRequisition {
  jobId?: string;
  contestNo?: string;
  column?: string[];
  locationsColumns?: number[];
}

export function parseTaleoSiteLine(line: string): TaleoSite | null {
  const [tenant, portal, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return tenant && /^\d+$/.test(portal ?? '') && name ? { tenant: tenant.toLowerCase(), portal, name } : null;
}

function getSites(): TaleoSite[] {
  const parse = (lines: string[]) => lines.map(parseTaleoSiteLine).filter((site): site is TaleoSite => site !== null);
  const only = parse(parseCsvEnv(process.env.TALEO_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_TALEO_SITES, ...parse(readPlatformDiscoveryLines('taleo'))];
  return Array.from(new Map(sites.map((site) => [site.tenant, site])).values());
}

/** A row's places: its location columns hold JSON arrays ("[\"US-TX-Port Arthur\"]"). */
function places(row: TaleoRequisition): string[] {
  const out: string[] = [];
  for (const index of row.locationsColumns ?? []) {
    const raw = String(row.column?.[index] ?? '');
    try {
      const parsed = JSON.parse(raw) as unknown;
      if (Array.isArray(parsed)) out.push(...parsed.map(String));
      else out.push(raw);
    } catch {
      if (raw) out.push(raw);
    }
  }
  // "US-TX-Port Arthur" -> "Port Arthur, TX, US"; other places ("Gordon Parks Academy K-8") stay as written.
  return Array.from(new Set(out.map((place) => (/^[A-Z]{2}-[A-Z0-9]{1,3}(?:-|$)/.test(place.trim())
    ? place.split('-').map((part) => part.trim()).filter(Boolean).reverse().join(', ')
    : place.trim())).filter(Boolean)));
}

const DAY_MS = 24 * 60 * 60 * 1000;

export function mapTaleoRequisition(site: TaleoSite, row: TaleoRequisition): NormalizedPortalJob | null {
  const title = String(row.column?.[0] ?? '').trim();
  const number = String(row.contestNo ?? row.jobId ?? '').trim();
  if (!title || !number) return null;
  const locationIndexes = new Set(row.locationsColumns ?? []);
  // A career section's columns can hold a closing date as well as the posting date ("Oct 26, 2026 11:59 PM" at Stony
  // Brook, "2046-01-01" at Alberta Health Services, 2026-10-06): the posting date is the latest one not in the future.
  const dates = (row.column ?? []).slice(1).filter((_, index) => !locationIndexes.has(index + 1))
    .map((value) => Date.parse(value)).filter((ms) => Number.isFinite(ms) && ms <= Date.now() + DAY_MS);
  const postedMs = dates.length > 0 ? Math.max(...dates) : NaN;
  const location = places(row).join('; ');
  return {
    title,
    company: site.name,
    location: location || 'Unknown',
    remote: /remote/i.test(`${title} ${location}`) ? 'Remote' : 'Unknown',
    type: /part[\s-]?time|\bPT\b/i.test(title) ? 'Part-time' : 'Full-time',
    sourceUrl: `https://${site.tenant}.taleo.net/careersection/jobdetail.ftl?job=${encodeURIComponent(number)}&lang=en`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: '',
    tags: ['Taleo'],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchPage(site: TaleoSite, pageNo: number): Promise<{ rows: TaleoRequisition[]; total: number }> {
  const url = `https://${site.tenant}.taleo.net/careersection/rest/jobboard/searchjobs?lang=en&portal=${site.portal}`;
  const response = await scraperFetch(url, {
    method: 'POST',
    signal: AbortSignal.timeout(60_000),
    headers: { 'Content-Type': 'application/json', Accept: 'application/json', tz: 'GMT-07:00' },
    body: JSON.stringify({
      multilineEnabled: false,
      sortingSelection: { sortBySelectionParam: '3', ascendingSortingOrder: 'false' },
      fieldData: { fields: { KEYWORD: '', LOCATION: '' }, valid: true },
      filterSelectionParam: { searchFilterSelections: [] },
      advancedSearchFiltersSelectionParam: { searchFilterSelections: [] },
      pageNo,
    }),
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as { requisitionList?: TaleoRequisition[]; pagingData?: { totalCount?: number } };
  if (!response.fromCache) await sleep(Number(process.env.TALEO_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  return { rows: data.requisitionList ?? [], total: Number(data.pagingData?.totalCount ?? 0) };
}

/** A career section's first page and the total it reports, for `boards -- check taleo`. */
export async function fetchTaleoFirstPage(tenant: string, portal: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const site: TaleoSite = { tenant, portal, name: name ?? '' };
  const first = await fetchPage(site, 1);
  const jobs = first.rows.map((row) => mapTaleoRequisition(site, row)).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: Math.max(first.total, jobs.length) };
}

async function fetchSite(site: TaleoSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  const keep = (rows: TaleoRequisition[]) => {
    for (const row of rows) {
      const mapped = mapTaleoRequisition(site, row);
      if (mapped) byUrl.set(mapped.sourceUrl, mapped);
    }
  };
  const first = await fetchPage(site, 1);
  keep(first.rows);
  const pages = Math.min(MAX_PAGES, Math.ceil(first.total / PAGE_SIZE));
  for (let pageNo = 2; pageNo <= pages && !isScrapeDeadlineReached(); pageNo += 1) {
    const page = await fetchPage(site, pageNo);
    if (page.rows.length === 0) break;
    keep(page.rows);
  }
  return Array.from(byUrl.values());
}

export async function fetchAllTaleoJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Taleo',
    boards: getSites(),
    describeBoard: (site) => `${site.tenant}/${site.portal}`,
    concurrency: Number(process.env.TALEO_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.TALEO_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
