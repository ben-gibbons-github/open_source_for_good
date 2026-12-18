import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { metaPairs } from '../core/JobMetaTags.js';
import { salaryFromRange, salaryPeriodFromLabel } from '../core/SalaryText.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { isScrapeDeadlineReached } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// ApplicantPro / isolved Talent Acquisition career sites ({site}.applicantpro.com, and the same platform under
// isolved's other domains: isolvedhire.com, applicantpool.com, recruitpro.com): cities, counties, school districts
// and small-to-mid employers (restaurants, hotels, trades, senior living). The /jobs/ page names the site's domain id; its job list
// comes from /core/jobs/{domainId}?getParams={json}, which returns at most 300 postings (with place,
// pay and dates). Larger sites are split by state, and a state still over 300 by city (the site's
// filter lists). Internal postings are left out. Sites: `site` or `site|name` lines in
// data/ats-discovery/applicantpro.txt, and `host` or `host|name` lines in isolvedhire.txt (a bare site is on
// isolvedhire.com; each domain's robots.txt names a sitemap index of its sites), or APPLICANTPRO_SITES (`site`
// or a host, which then replaces the lists).
const LIST_CAP = 300;
const MAX_REQUESTS_PER_SITE = 2500;
const DEFAULT_CONCURRENCY = 3;
const DEFAULT_REQUEST_DELAY_MS = 200;
const PAGE_DELAY_MS = 250;

export const DEFAULT_APPLICANTPRO_SITES = ['mavistire'];

export interface ApplicantProSite {
  site: string;
  name?: string;
  /** The site's domain when it isn't applicantpro.com. */
  domain?: IsolvedDomain;
}

const ISOLVED_DOMAINS = ['isolvedhire.com', 'applicantpool.com', 'recruitpro.com'] as const;
type IsolvedDomain = typeof ISOLVED_DOMAINS[number];

/** The site's host: {site}.applicantpro.com or {site}.isolvedhire.com. */
export function applicantProHost(site: ApplicantProSite): string {
  return `${site.site}.${site.domain ?? 'applicantpro.com'}`;
}

interface ApplicantProJob {
  id?: number;
  title?: string;
  city?: string;
  abbreviation?: string;
  iso3?: string;
  startDateRef?: string;
  endDateRef?: string;
  untilFilled?: number;
  orgTitle?: string | null;
  workplaceType?: string | null;
  employmentType?: string | null;
  jobCategory?: string | null;
  payType?: string | null;
  payTypeFrame?: string | null;
  minSalary?: string | null;
  maxSalary?: string | null;
  jobUrl?: string;
}

interface ListResult {
  jobs: ApplicantProJob[];
  jobCount: number;
}

/** A `site` or `site|name` line, the site given as a host on another isolved domain; `domain` is a bare site's. */
export function parseApplicantProSiteLine(line: string, domain?: IsolvedDomain): ApplicantProSite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  const match = String(host ?? '').toLowerCase().match(/^([a-z0-9][a-z0-9-]*)(?:\.([a-z0-9-]+\.com))?$/);
  if (!match) return null;
  const hostDomain = match[2];
  if (hostDomain && hostDomain !== 'applicantpro.com' && !(ISOLVED_DOMAINS as readonly string[]).includes(hostDomain)) return null;
  const siteDomain = hostDomain ? ISOLVED_DOMAINS.find((known) => known === hostDomain) : domain;
  return { site: match[1], ...(name ? { name } : {}), ...(siteDomain ? { domain: siteDomain } : {}) };
}

function getSites(): ApplicantProSite[] {
  const parse = (lines: string[], domain?: IsolvedDomain) =>
    lines.map((line) => parseApplicantProSiteLine(line, domain)).filter((site): site is ApplicantProSite => site !== null);
  const only = parse(parseCsvEnv(process.env.APPLICANTPRO_SITES));
  const sites = only.length > 0 ? only : [
    ...DEFAULT_APPLICANTPRO_SITES.map((site) => ({ site })),
    ...parse(readPlatformDiscoveryLines('applicantpro')),
    ...parse(readPlatformDiscoveryLines('isolvedhire'), 'isolvedhire.com'),
  ];
  return Array.from(new Map(sites.map((site) => [applicantProHost(site), site])).values());
}

/** The site's domain id and name from its /jobs/ page. */
export function parseApplicantProPage(html: string): { domainId: string; name: string } | null {
  const domainId = html.match(/domainId\s*:\s*(\d+)/)?.[1] ?? html.match(/"domain_id":"(\d+)"/)?.[1];
  if (!domainId) return null;
  const name = (html.match(/"career_site_name":"([^"]*)"/)?.[1] ?? html.match(/"organization_name":"([^"]*)"/)?.[1] ?? '')
    .replace(/\\u([0-9a-f]{4})/gi, (_, code: string) => String.fromCharCode(parseInt(code, 16))).replace(/\\\//g, '/').trim();
  return { domainId, name };
}

function isoCountry(iso3: string | undefined): string {
  const code = String(iso3 ?? '').toUpperCase();
  return code === 'USA' ? 'US' : code === 'CAN' ? 'CA' : code;
}

export function mapApplicantProJob(site: ApplicantProSite, company: string, job: ApplicantProJob): NormalizedPortalJob | null {
  const title = String(job.title ?? '').trim();
  if (!job.id || !title) return null;
  const location = [job.city, job.abbreviation, isoCountry(job.iso3)].map((part) => String(part ?? '').trim()).filter(Boolean).join(', ');
  const postedMs = Date.parse(String(job.startDateRef ?? ''));
  const closesMs = Date.parse(String(job.endDateRef ?? ''));
  const employment = String(job.employmentType ?? '');
  const workplace = String(job.workplaceType ?? '');
  const period = salaryPeriodFromLabel(job.payTypeFrame) ?? salaryPeriodFromLabel(job.payType);
  return {
    title,
    company: site.name || company || 'Employer not named',
    location: location || 'Unknown',
    remote: /remote/i.test(`${workplace} ${title}`) ? 'Remote' : /hybrid/i.test(workplace) ? 'Hybrid' : 'Unknown',
    type: /part/i.test(employment) ? 'Part-time' : /temp|seasonal/i.test(employment) ? 'Temporary' : /intern/i.test(employment) ? 'Internship' : /contract/i.test(employment) ? 'Contract' : 'Full-time',
    sourceUrl: job.jobUrl || `https://${applicantProHost(site)}/jobs/${job.id}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: '',
    tags: ['ApplicantPro'],
    ...postedSalary(salaryFromRange(job.minSalary, job.maxSalary, 'USD', period ?? ['hour', 'year'])),
    meta: [
      ...metaPairs('department', job.orgTitle ?? ''),
      ...metaPairs('category', job.jobCategory ?? ''),
      ...(Number.isFinite(closesMs) && !job.untilFilled ? metaPairs('closing', new Date(closesMs).toISOString().slice(0, 10)) : []),
    ],
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function getJson<T>(url: string): Promise<T> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/json' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const data = await response.json() as T;
  if (!response.fromCache) await sleep(Number(process.env.APPLICANTPRO_PAGE_DELAY_MS ?? PAGE_DELAY_MS));
  return data;
}

async function fetchSitePage(site: ApplicantProSite): Promise<{ domainId: string; name: string }> {
  const pageUrl = `https://${applicantProHost(site)}/jobs/`;
  const pageResponse = await scraperFetch(pageUrl, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { cacheScope: cacheScopeForDays(7) });
  if (!pageResponse.ok) throw new HttpStatusError(pageResponse.status, pageUrl, pageResponse.statusText);
  const page = parseApplicantProPage(await pageResponse.text());
  if (!page) throw new HttpStatusError(404, pageUrl, 'no job list on this site');
  return page;
}

/**
 * A site's first list (up to 300 postings) and the count it reports, for `boards -- check isolvedhire`: `host` is
 * {site}.isolvedhire.com (or another isolved domain, or applicantpro.com). No name given: the site's own.
 */
export async function fetchApplicantProFirstPage(host: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const site = parseApplicantProSiteLine(host);
  if (!site) throw new HttpStatusError(404, host, 'not an ApplicantPro or isolved site');
  const page = await fetchSitePage(site);
  const params = { isInternal: 0, showLocation: 1, showEmploymentType: 1, showPayFrequency: 1 };
  const url = `https://${applicantProHost(site)}/core/jobs/${page.domainId}?getParams=${encodeURIComponent(JSON.stringify(params))}`;
  const data = await getJson<{ data?: { jobs?: ApplicantProJob[]; jobCount?: number } }>(url);
  const jobs = (data.data?.jobs ?? []).map((job) => mapApplicantProJob({ ...site, ...(name ? { name } : {}) }, page.name, job))
    .filter((job): job is NormalizedPortalJob => job !== null);
  return { jobs, total: Math.max(Number(data.data?.jobCount ?? 0), jobs.length) };
}

async function fetchSite(site: ApplicantProSite): Promise<NormalizedPortalJob[]> {
  const page = await fetchSitePage(site);
  const base = `https://${applicantProHost(site)}/core/jobs/${page.domainId}`;
  const byId = new Map<number, ApplicantProJob>();
  const maxRequests = Number(process.env.APPLICANTPRO_MAX_REQUESTS_PER_SITE || MAX_REQUESTS_PER_SITE);
  let requests = 0;
  const list = async (filters: Record<string, string | number>): Promise<ListResult> => {
    requests += 1;
    const params = { isInternal: 0, showLocation: 1, showEmploymentType: 1, showPayFrequency: 1, ...filters };
    const data = await getJson<{ success?: boolean; data?: { jobs?: ApplicantProJob[]; jobCount?: number } }>(`${base}?getParams=${encodeURIComponent(JSON.stringify(params))}`);
    const jobs = data.data?.jobs ?? [];
    for (const job of jobs) if (job.id) byId.set(job.id, job);
    return { jobs, jobCount: Number(data.data?.jobCount ?? jobs.length) };
  };

  const all = await list({});
  if (all.jobCount > all.jobs.length && all.jobs.length >= LIST_CAP) {
    const filters = await getJson<{ stateId?: Array<{ id: string | number }>; city?: Array<{ id: string }> }>(
      `${base}/search-filters/all?domainId=${page.domainId}&isInternal=0&showLocation=1`);
    let overflow = false;
    for (const state of (filters.stateId ?? []).filter((entry) => entry.id !== '')) {
      if (isScrapeDeadlineReached() || requests >= maxRequests) break;
      const result = await list({ stateId: state.id });
      if (result.jobCount > result.jobs.length && result.jobs.length >= LIST_CAP) overflow = true;
    }
    // A state with more than the list shows: go city by city (the site's whole city list).
    if (overflow) {
      for (const city of (filters.city ?? []).filter((entry) => entry.id !== '')) {
        if (byId.size >= all.jobCount || isScrapeDeadlineReached() || requests >= maxRequests) break;
        await list({ city: city.id });
      }
    }
  }
  return Array.from(byId.values()).map((job) => mapApplicantProJob(site, page.name, job)).filter((job): job is NormalizedPortalJob => job !== null);
}

export async function fetchAllApplicantProJobs(): Promise<ScrapedJob[]> {
  return scrapeBoards({
    source: 'ApplicantPro',
    boards: getSites(),
    describeBoard: (site) => (site.domain ? applicantProHost(site) : site.site),
    concurrency: Number(process.env.APPLICANTPRO_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.APPLICANTPRO_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: fetchSite,
  });
}
