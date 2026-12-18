import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// symplr (HealthcareSource) career sites ({client}.hcshiring.com): hospitals, nursing homes and senior
// living. Their public JSON API (/api/jobs?page=N) lists 10 postings a page with the facility, its
// address, pay and a summary. Postings are filed under the client's own name (a site can list hundreds
// of facilities, and employer AI is keyed by name); the facility becomes a meta tag. Internal-only
// postings are skipped. Sites: `client|name` lines in data/ats-discovery/symplr.txt, or SYMPLR_SITES
// (which then replaces the list).
const MAX_PAGES = 1000;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 250;
const DAY_MS = 24 * 60 * 60 * 1000;

export const DEFAULT_SYMPLR_SITES: SymplrSite[] = [
  { client: 'lifecarecareers', name: 'Life Care Centers of America' },
];

export interface SymplrSite {
  client: string;
  name: string;
}

interface SymplrJob {
  id?: string;
  title?: string;
  summary?: string;
  isInternalOnly?: boolean;
  organization?: string;
  city?: string;
  state?: string;
  lastOpening?: string;
  validThrough?: string | null;
  compensationMin?: number | null;
  compensationMax?: number | null;
  googleEmploymentType?: string | null;
  googleSalaryUnit?: string | null;
  education?: string | null;
  experienceYears?: number | null;
  publicFieldValues?: Array<{ name?: string; value?: string; standardName?: string | null }>;
}

export function parseSymplrSiteLine(line: string): SymplrSite | null {
  const [client, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9-]+$/i.test(client ?? '') && name ? { client: client.toLowerCase(), name } : null;
}

function getSites(): SymplrSite[] {
  const parse = (lines: string[]) => lines.map(parseSymplrSiteLine).filter((site): site is SymplrSite => site !== null);
  const only = parse(parseCsvEnv(process.env.SYMPLR_SITES));
  const sites = only.length > 0 ? only : [...DEFAULT_SYMPLR_SITES, ...parse(readPlatformDiscoveryLines('symplr'))];
  return Array.from(new Map(sites.map((site) => [site.client, site])).values());
}

function employmentType(job: SymplrJob): string {
  const status = job.publicFieldValues?.find((field) => field.standardName === 'Status' || /employment status|job type/i.test(field.name ?? ''))?.value ?? '';
  const raw = `${job.googleEmploymentType ?? ''} ${status}`;
  if (/part/i.test(raw)) return 'Part-time';
  if (/per[\s_-]?diem|prn|temporary|temp\b/i.test(raw)) return 'Temporary';
  if (/contract/i.test(raw)) return 'Contract';
  if (/intern/i.test(raw)) return 'Internship';
  return 'Full-time';
}

export function mapSymplrJob(site: SymplrSite, job: SymplrJob, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  if (!job.id || !title || job.isInternalOnly) return null;
  const validThroughMs = Date.parse(String(job.validThrough ?? ''));
  if (Number.isFinite(validThroughMs) && validThroughMs < nowMs - DAY_MS) return null;
  const location = [job.city, job.state].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
  const postedMs = Date.parse(String(job.lastOpening ?? ''));
  const period = salaryPeriodFromLabel(job.googleSalaryUnit);
  return {
    title,
    company: site.name,
    location: location ? `${location}, US` : 'Unknown',
    remote: /\bremote\b/i.test(title) ? 'Remote' : 'Unknown',
    type: employmentType(job),
    sourceUrl: `https://${site.client}.hcshiring.com/jobs/${job.id}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: String(job.summary ?? '').replace(/^[\s:]+/, ''),
    tags: ['symplr'],
    ...postedSalary(salaryFromRange(job.compensationMin, job.compensationMax, 'USD', period ?? ['hour', 'year'])),
    meta: [
      ...metaPairs('facility', job.organization ?? ''),
      ...metaPairs('education', job.education ?? ''),
      ...(Number(job.experienceYears) > 0 ? metaPairs('experience_years', `${job.experienceYears}+`) : []),
      ...(job.publicFieldValues ?? []).filter((field) => /shift/i.test(field.name ?? '')).flatMap((field) => metaPairs('shift', field.value ?? '')),
    ],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchSite(site: SymplrSite): Promise<NormalizedPortalJob[]> {
  const byUrl = new Map<string, NormalizedPortalJob>();
  let totalPages = 1;
  for (let page = 1; page <= Math.min(totalPages, MAX_PAGES) && !(page > 1 && isScrapeDeadlineReached()); page += 1) {
    const url = `https://${site.client}.hcshiring.com/api/jobs?page=${page}`;
    const response = await scraperFetch(url, {
      method: 'GET',
      signal: AbortSignal.timeout(60_000),
      headers: { Accept: 'application/json' },
    // Newest openings first, so pages shift daily.
    }, { cacheScope: cacheScopeForDays(1) });
    if (!response.ok) {
      if (page === 1) throw new HttpStatusError(response.status, url, response.statusText);
      break;
    }
    const data = await response.json() as { jobs?: SymplrJob[]; meta?: { totalPages?: number } };
    totalPages = Number(data.meta?.totalPages ?? 1);
    const jobs = data.jobs ?? [];
    if (jobs.length === 0) break;
    for (const raw of jobs) {
      const job = mapSymplrJob(site, raw);
      if (job) byUrl.set(job.sourceUrl, job);
    }
    if (!response.fromCache) await sleep(Number(process.env.SYMPLR_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  }
  return Array.from(byUrl.values());
}

/** One site's first page and the total its pages hold, for `boards -- check symplr`. */
export async function fetchSymplrFirstPage(client: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const site = { client, name: name ?? '' };
  const url = `https://${client}.hcshiring.com/api/jobs?page=1`;
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(60_000), headers: { Accept: 'application/json' } },
    { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as { jobs?: SymplrJob[]; meta?: { totalPages?: number } };
  const jobs = (data.jobs ?? []).map((raw) => mapSymplrJob(site, raw)).filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: Math.max(1, Number(data.meta?.totalPages ?? 1)) * jobs.length };
}

export async function fetchAllSymplrJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'Symplr',
    boards: getSites(),
    describeBoard: (site) => site.client,
    concurrency: Number(process.env.SYMPLR_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.SYMPLR_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
