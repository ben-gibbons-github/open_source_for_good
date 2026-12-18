import type { ScrapedJob } from '../core/ScrapedJob.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { readLabeledJobFields, type LabeledField } from '../core/LabeledJobFields.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { isPartialDescription } from '../db/ScrapedJobsDb.js';

// Eightfold career sites ({tenant}.eightfold.ai/careers?domain={domain}) front hiring at Starbucks,
// defense and industrial companies and some banks. Their search API (/api/pcsx/search, allowed in
// robots.txt) pages 10 postings at a time with title, places and date, but no description (that
// would take a request per posting); older sites answer /api/apply/v2/jobs, 100 at a time with the
// description. Extra sites: `tenant|domain|name` lines in data/ats-discovery/eightfold.txt, or
// EIGHTFOLD_SITES (which then replaces the list below).

export interface EightfoldSite {
  tenant: string;
  domain: string;
  name: string;
}

export const DEFAULT_EIGHTFOLD_SITES: EightfoldSite[] = [
  { tenant: 'starbucks', domain: 'starbucks.com', name: 'Starbucks' },
  { tenant: 'lockheedmartin', domain: 'lockheedmartin.com', name: 'Lockheed Martin' },
  { tenant: 'ngc', domain: 'ngc.com', name: 'Northrop Grumman' },
  { tenant: 'citi', domain: 'citi.com', name: 'Citi' },
  { tenant: 'eaton', domain: 'eaton.com', name: 'Eaton' },
  { tenant: 'kdrp', domain: 'kdrp.com', name: 'Keurig Dr Pepper' },
  { tenant: 'fluor', domain: 'fluor.com', name: 'Fluor' },
  { tenant: 'app', domain: 'grupobimbo.com', name: 'Bimbo Bakeries USA' },
  { tenant: 'johndeere', domain: 'johndeere.com', name: 'John Deere' },
  { tenant: 'app', domain: 'lumen.com', name: 'Lumen' },
];

const PCSX_PAGE_SIZE = 10;
const APPLY_PAGE_SIZE = 100;
const MAX_JOBS_PER_SITE = 60_000;
const DEFAULT_CONCURRENCY = 2;
const DEFAULT_REQUEST_DELAY_MS = 200;
// Between pages of one site (Starbucks alone is ~2,200 pages of 10).
const PAGE_DELAY_MS = 150;

interface EightfoldPosition {
  id?: number | string;
  name?: string;
  locations?: string[];
  location?: string;
  postedTs?: number;
  t_create?: number;
  department?: string | null;
  workLocationOption?: string | null;
  job_description?: string;
  canonicalPositionUrl?: string;
  // The employer's custom fields: efcustomTextCustpayrange: ["$85,300.00 - $158,300.00"], ...
  [customField: `efcustomText${string}`]: unknown;
}

/** An employer's custom fields as label/value pairs ("efcustomTextCustpayrange" -> "payrange"). */
function customFields(position: EightfoldPosition): LabeledField[] {
  return Object.entries(position)
    .filter(([key]) => key.startsWith('efcustomText'))
    .flatMap(([key, value]) => {
      const label = key.replace(/^efcustomText(?:Cust)?/, '').replace(/V\d+$/, '').replace(/pay ?range|payrange/i, 'pay range').replace(/salary/i, ' salary');
      return (Array.isArray(value) ? value : [value]).map((item) => ({ label, value: String(item ?? '') }));
    });
}

export function parseEightfoldSiteLine(line: string): EightfoldSite | null {
  const [tenant, domain, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return tenant && domain && name ? { tenant: tenant.toLowerCase(), domain: domain.toLowerCase(), name } : null;
}

function getEightfoldSites(): EightfoldSite[] {
  const parse = (lines: string[]) => lines.map(parseEightfoldSiteLine).filter((site): site is EightfoldSite => site !== null);
  const only = parse(parseCsvEnv(process.env.EIGHTFOLD_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_EIGHTFOLD_SITES, ...parse(readPlatformDiscoveryLines('eightfold'))];
  return Array.from(new Map(sites.map((site) => [`${site.tenant}|${site.domain}`, site])).values());
}

function siteBase(site: EightfoldSite): string {
  return `https://${site.tenant}.eightfold.ai`;
}

// "Update before Posting: RO - Unspecified USA, United States" -> "Unspecified USA, United States".
function cleanPlace(place: string): string {
  return place.replace(/^update before posting:\s*/i, '').replace(/^[A-Z]{2}\s+-\s+/, '').trim();
}

export function mapEightfoldPosition(site: EightfoldSite, position: EightfoldPosition): NormalizedPortalJob | null {
  const title = String(position.name ?? '').trim();
  if (!position.id || !title) return null;
  const places = Array.from(new Set((position.locations ?? [position.location ?? '']).map((place) => cleanPlace(String(place ?? ''))).filter((place) => place && !/^remote$/i.test(place))));
  const remoteText = `${position.workLocationOption ?? ''} ${(position.locations ?? []).join(' ')}`;
  const postedSeconds = Number(position.postedTs ?? position.t_create);
  const custom = readLabeledJobFields(customFields(position), { location: places[0] });
  return {
    title,
    company: site.name,
    location: places.join('; ') || 'Unknown',
    remote: /remote/i.test(remoteText) ? 'Remote' : /hybrid/i.test(remoteText) ? 'Hybrid' : 'Unknown',
    type: /part[\s-]?time/i.test(title) ? 'Part-time' : 'Full-time',
    sourceUrl: `${siteBase(site)}/careers/job/${position.id}?domain=${site.domain}`,
    posted: Number.isFinite(postedSeconds) && postedSeconds > 0 ? new Date(postedSeconds * 1000).toISOString() : undefined,
    description: sanitizeJobDescription(position.job_description ?? (position.department ? `Department: ${position.department}` : '')),
    tags: ['Eightfold'],
    ...postedSalary(custom.salary),
    meta: [
      ...metaPairs('department', position.department ?? ''),
      ...metaPairs('workplace_type', String(position.workLocationOption ?? '').replace(/_/g, ' ')),
      ...custom.meta,
    ],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

// The search API gives no description (each job stored only its department, 2026-10-06); the position details call
// (/api/pcsx/position_details, allowed in robots.txt) gives the whole posting and the employer's custom fields, pay range
// included (the owner's "repair missing or truncated summaries"). Up to EIGHTFOLD_DETAILS_PER_RUN are fetched a run, shared by
// every site, and kept 30 days in the HTTP cache; a job filled this way keeps its text when a later run doesn't reach it.
const DEFAULT_DETAILS_PER_RUN = 10_000;
let detailsFetchedThisRun = 0;

async function addEightfoldDetails(site: EightfoldSite, byUrl: Map<string, NormalizedPortalJob>): Promise<void> {
  const cap = Number(process.env.EIGHTFOLD_DETAILS_PER_RUN ?? DEFAULT_DETAILS_PER_RUN);
  for (const [sourceUrl, job] of byUrl) {
    if (!isPartialDescription(job.description)) continue;
    if (isScrapeDeadlineReached() || detailsFetchedThisRun >= cap) return;
    const id = sourceUrl.match(/\/careers\/job\/([^/?#]+)/)?.[1];
    if (!id) continue;
    const url = `${siteBase(site)}/api/pcsx/position_details?position_id=${encodeURIComponent(id)}&domain=${encodeURIComponent(site.domain)}&hl=en`;
    try {
      const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'application/json' } },
        { cacheScope: cacheScopeForDays(30), quiet: true });
      if (!response.fromCache) {
        detailsFetchedThisRun += 1;
        await sleep(Number(process.env.EIGHTFOLD_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
      }
      if (!response.ok) continue;
      const data = ((await response.json()) as { data?: EightfoldPosition & { jobDescription?: string } }).data;
      if (!data?.jobDescription) continue;
      const mapped = mapEightfoldPosition(site, { ...data, id: data.id ?? id, job_description: data.jobDescription });
      if (mapped && !isPartialDescription(mapped.description)) byUrl.set(sourceUrl, { ...mapped, sourceUrl, descriptionSource: 'job page' });
    } catch {
      // One detail failing leaves that job without its description.
    }
  }
}

async function fetchJson(url: string): Promise<unknown> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  // Newest first, so pages shift daily.
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  if (!response.fromCache) await sleep(Number(process.env.EIGHTFOLD_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  return response.json();
}

async function fetchEightfoldSite(site: EightfoldSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  const keep = (positions: EightfoldPosition[] | undefined) => {
    for (const position of positions ?? []) {
      const mapped = mapEightfoldPosition(site, position);
      if (mapped) byUrl.set(mapped.sourceUrl, mapped);
    }
  };
  const pcsx = (start: number) => `${siteBase(site)}/api/pcsx/search?domain=${encodeURIComponent(site.domain)}&query=&location=&start=${start}`;
  const apply = (start: number) => `${siteBase(site)}/api/apply/v2/jobs?domain=${encodeURIComponent(site.domain)}&start=${start}&num=${APPLY_PAGE_SIZE}`;

  const first = await fetchJson(pcsx(0)).catch(() => null) as { data?: { count?: number; positions?: EightfoldPosition[] } } | null;
  const total = Number(first?.data?.count ?? 0);
  if (total > 0) {
    keep(first?.data?.positions);
    for (let start = PCSX_PAGE_SIZE; start < Math.min(total, MAX_JOBS_PER_SITE) && !isScrapeDeadlineReached(); start += PCSX_PAGE_SIZE) {
      const page = await fetchJson(pcsx(start)) as { data?: { positions?: EightfoldPosition[] } };
      if ((page.data?.positions ?? []).length === 0) break;
      keep(page.data?.positions);
    }
    await addEightfoldDetails(site, byUrl);
    return Array.from(byUrl.values());
  }
  const older = await fetchJson(apply(0)) as { count?: number; positions?: EightfoldPosition[] };
  keep(older.positions);
  for (let start = APPLY_PAGE_SIZE; start < Math.min(Number(older.count ?? 0), MAX_JOBS_PER_SITE) && !isScrapeDeadlineReached(); start += APPLY_PAGE_SIZE) {
    const page = await fetchJson(apply(start)) as { positions?: EightfoldPosition[] };
    if ((page.positions ?? []).length === 0) break;
    keep(page.positions);
  }
  return Array.from(byUrl.values());
}

export async function fetchAllEightfoldJobs(): Promise<ScrapedJob[]> {
  detailsFetchedThisRun = 0;
  return scrapeBoards({
    source: 'Eightfold',
    boards: getEightfoldSites(),
    describeBoard: (site) => `${site.tenant}/${site.domain}`,
    concurrency: Number(process.env.EIGHTFOLD_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.EIGHTFOLD_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchEightfoldSite,
  });
}
