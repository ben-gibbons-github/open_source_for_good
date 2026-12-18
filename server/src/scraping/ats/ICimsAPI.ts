import type { ScrapedJob } from '../core/ScrapedJob.js';
import { getDiscoveredCompanySlugs, readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, prettifyCompanySlug, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { readLabeledJobFields } from '../core/LabeledJobFields.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { sanitizeJobDescription } from '../core/ScrapeDescriptionUtils.js';
import { isScrapeDeadlineReached, isStreamedJobs } from '../core/ScrapeRunContext.js';
import { scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isUnnamedEmployer } from '../core/UnnamedEmployer.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';
import { mapEmployerSitePosting, type EmployerSite } from './EmployerSitesAPI.js';

// iCIMS career sites ({host}.icims.com, hosts listed in data/ats-discovery/icims.txt, found in
// Common Crawl) have no public JSON feed, but their search page lists 20 jobs per page as cards
// with title, location, post date and the start of the description. The employer's name is in
// the page title ("Job Listings at Cook Group", "Careers at OneBlood"); a `host|name` line in
// icims.txt names it where the title doesn't ("Careers at Dental Office").

// Some boards' search pages only send the visitor on to the employer's own career site (CommonSpirit's to
// commonspirit.careers, Hackensack Meridian's, UnityPoint's: 22 boards, ~14k jobs on 2026-10-10), so they list no
// jobs. Their sitemap (named in the board's robots.txt) still lists every open job page, and each job page carries a
// JobPosting, so those boards are read from the sitemap: up to ICIMS_SITEMAP_MAX_JOBS pages a board, cached 3 days.

// 100 pages (2,000 jobs) cut Allied Universal's board, H&R Block's and ~10 more short (2026-10-07).
const MAX_PAGES_PER_BOARD = 1_000;
const DEFAULT_SITEMAP_MAX_JOBS = 6_000;
const DEFAULT_CONCURRENCY = 4;
const DEFAULT_REQUEST_DELAY_MS = 300;
// Host prefixes that name the site, not the employer (careers-athletico -> athletico).
const HOST_PREFIX = /^(?:careers|career|jobs|job|external|externalcareers|apply|application|applyat|hiring|recruiting|join)-/;

function searchUrl(host: string, page: number): string {
  return `https://${host}.icims.com/jobs/search?ss=1&in_iframe=1&pr=${page}`;
}

async function fetchSearchPage(host: string, page: number): Promise<string> {
  const url = searchUrl(host, page);
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(30_000),
    headers: { Accept: 'text/html' },
  });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return response.text();
}

export function parseIcimsEmployer(html: string, host: string): string {
  const title = sanitizeJobDescription(html.match(/<title>([^<]{1,300})<\/title>/i)?.[1] ?? '');
  const lastPart = title.split('|').pop()?.trim() ?? '';
  const named = lastPart.match(/(?:job listings|careers|jobs|job opportunities|career opportunities) (?:at|with) (.+)$/i)?.[1]?.trim();
  // "Careers at Careers" (Dayton Freight's site, 2026-10-06) names no one: the host does.
  return named && !isUnnamedEmployer(named) ? named : prettifyCompanySlug(host.replace(HOST_PREFIX, ''));
}

/** "US-IL-Bannockburn" -> "Bannockburn, IL, US"; several locations are joined with "; ". */
export function formatIcimsLocation(raw: string): string {
  const places = raw.split(/\s*\|\s*|\s*;\s*/).map((place) => place.trim()).filter(Boolean).slice(0, 3).map((place) => {
    const [country, region, ...rest] = place.split('-').map((part) => part.trim());
    const city = rest.join('-');
    if (!region && !city) return country;
    return [city, region, country].filter(Boolean).join(', ');
  });
  return places.join('; ') || 'Unknown';
}

/** Label/value pairs on a job card: header spans ("field-label") and <dt>/<dd> pairs. */
function cardFields(card: string): Array<{ label: string; value: string; title?: string }> {
  const fields: Array<{ label: string; value: string; title?: string }> = [];
  const add = (label: string, valueHtml: string) => {
    const title = valueHtml.match(/title="([^"]+)"/)?.[1];
    fields.push({ label: sanitizeJobDescription(label), value: sanitizeJobDescription(valueHtml.replace(/<span class="sr-only">[\s\S]*?<\/span>/g, '')), title });
  };
  for (const match of card.matchAll(/<dt class="iCIMS_JobHeaderField">([\s\S]*?)<\/dt>\s*<dd class="iCIMS_JobHeaderData">([\s\S]*?)<\/dd>/g)) {
    add(match[1], match[2]);
  }
  for (const match of card.matchAll(/<div class="col-xs-6 header (?:left|right)">\s*<span class="sr-only field-label">([^<]*)<\/span>\s*(<span[\s\S]*?)<\/div>/g)) {
    add(match[1], match[2]);
  }
  return fields;
}

function jobTypeFrom(value: string): string {
  if (/part[\s-]?time/i.test(value)) return 'Part-time';
  if (/temp|seasonal/i.test(value)) return 'Temporary';
  if (/contract/i.test(value)) return 'Contract';
  if (/intern/i.test(value)) return 'Internship';
  return 'Full-time';
}

export function parseIcimsSearchPage(html: string, host: string): { jobs: NormalizedPortalJob[]; pageCount: number; employer: string } {
  const pageCount = Number(html.match(/Page \d+ of (\d+)/)?.[1] ?? 1);
  const employer = parseIcimsEmployer(html, host);
  const jobs: NormalizedPortalJob[] = [];
  for (const card of html.split(/<li class="iCIMS_JobCardItem"/).slice(1)) {
    const link = card.match(/href="(https:\/\/[a-z0-9-]+\.icims\.com\/jobs\/(\d+)\/[^"?]*\/job)/i);
    const title = sanitizeJobDescription(card.match(/<h3[^>]*>([\s\S]*?)<\/h3>/i)?.[1] ?? '');
    if (!link || !title) continue;
    const fields = cardFields(card);
    const field = (pattern: RegExp) => fields.find((entry) => pattern.test(entry.label));
    // Prefer iCIMS's own "US-NC-Charlotte" format; some sites also have a free-text "Location" (a site name).
    const locationFields = fields.filter((entry) => /location/i.test(entry.label));
    const location = (locationFields.find((entry) => /^[A-Z]{2}(?:-|$)/.test(entry.value))
      ?? locationFields.find((entry) => /job locations?/i.test(entry.label)) ?? locationFields[0])?.value ?? '';
    const postedText = field(/post(?:ed)? date|date posted/i)?.title;
    const postedMs = postedText ? Date.parse(postedText) : Number.NaN;
    const workplace = `${field(/remote|work (?:status|type|arrangement|location)/i)?.value ?? ''} ${location} ${title}`;
    const description = sanitizeJobDescription(card.match(/<div class="col-xs-12 description">([\s\S]*?)<\/div>/i)?.[1] ?? '');
    const formattedLocation = formatIcimsLocation(location);
    const labeled = readLabeledJobFields(fields, { location: formattedLocation });
    jobs.push({
      title,
      company: employer,
      location: formattedLocation,
      remote: /remote/i.test(workplace) ? 'Remote' : /hybrid/i.test(workplace) ? 'Hybrid' : 'Unknown',
      type: jobTypeFrom(field(/position type|job type|employment type|schedule/i)?.value ?? ''),
      sourceUrl: link[1],
      posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
      description,
      tags: ['iCIMS', ...(field(/category/i)?.value ? [field(/category/i)!.value] : [])],
      ...postedSalary(labeled.salary),
      meta: labeled.meta,
    });
  }
  return { jobs, pageCount: Number.isFinite(pageCount) && pageCount > 0 ? pageCount : 1, employer };
}

export function normalizeIcimsHost(host: string): string {
  return host.trim().toLowerCase().replace(/^https?:\/\//, '').replace(/\.icims\.com.*$/, '');
}

/**
 * Portals for an employer's own staff, new hires or students ("internal-lhs", "employees-wakemed",
 * "newhire-brookdalecc", "studentemployment-stthomas"), and iCIMS's own hosts ("cdn02"): the public
 * can't apply there.
 */
export function isPublicIcimsHost(host: string): boolean {
  return !/^(?:internal|employees?|intranet|staff|staffinternal|newhires?|onboarding|studentemployment|students?)-|^cdn\d*$/.test(host);
}

/** Employer names given in icims.txt (`host|name`). */
export function icimsNamedEmployers(lines: readonly string[]): Map<string, string> {
  return new Map(lines.filter((line) => line.includes('|')).map((line) => {
    const [host, ...name] = line.split('|');
    return [normalizeIcimsHost(host), name.join('|').trim()] as [string, string];
  }).filter(([host, name]) => host && name));
}

/** A search page that lists nothing and only sends the visitor on to another site (window.top.location). */
export function isForwardingSearchPage(html: string): boolean {
  return !html.includes('iCIMS_JobCardItem') && /window\.top\.location\.href\s*=\s*['"]/.test(html);
}

/** The board's own job pages listed in its sitemap (other hosts' and non-job entries left out). */
export function parseIcimsSitemap(xml: string, host: string): string[] {
  const own = `https://${host}.icims.com/jobs/`;
  const links = Array.from(xml.matchAll(/<loc>\s*(https:\/\/[a-z0-9-]+\.icims\.com\/jobs\/\d+\/[^<?#\s]*\/job)\s*<\/loc>/gi), (match) => match[1]);
  return [...new Set(links.filter((link) => link.toLowerCase().startsWith(own)))];
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchIcimsSitemapJobs(host: string, name: string | undefined, maxJobs: number): Promise<{ jobs: NormalizedPortalJob[]; listed: number }> {
  const sitemapUrl = `https://${host}.icims.com/sitemap.xml`;
  const sitemap = await scraperFetch(sitemapUrl, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/xml,text/xml' },
  }, { cacheScope: cacheScopeForDays(1) });
  if (!sitemap.ok) throw new HttpStatusError(sitemap.status, sitemapUrl, sitemap.statusText);
  const listed = parseIcimsSitemap(await sitemap.text(), host);
  const links = listed.slice(0, maxJobs);
  // A forwarding board's pages name the facility ("Careers at CHI Health Missouri Valley"): a `host|name` line in
  // icims.txt names the employer, else the host does.
  const site: EmployerSite = { indexUrl: sitemapUrl, pathPrefix: '/jobs/', name: name || parseIcimsEmployer('', host) };
  const delayMs = Number(process.env.ICIMS_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS);
  const jobs: NormalizedPortalJob[] = [];
  for (const link of links) {
    if (isScrapeDeadlineReached()) break;
    let html: string;
    try {
      const page = await scraperFetch(`${link}?in_iframe=1`, {
        method: 'GET',
        signal: AbortSignal.timeout(45_000),
        headers: { Accept: 'text/html' },
      }, { cacheScope: cacheScopeForDays(3) });
      if (!page.fromCache) await sleep(delayMs);
      if (!page.ok) continue;
      html = await page.text();
    } catch {
      // One page that fails is that job missing this run, not the board.
      continue;
    }
    const posting = readJobPostingNode(html);
    const job = posting ? mapEmployerSitePosting(site, link, posting) : null;
    if (job) jobs.push({ ...job, tags: ['iCIMS'] });
  }
  return { jobs, listed: listed.length };
}

async function fetchIcimsBoard(host: string, name?: string): Promise<NormalizedPortalJob[]> {
  const html = await fetchSearchPage(host, 0);
  if (isForwardingSearchPage(html)) {
    return (await fetchIcimsSitemapJobs(host, name, Number(process.env.ICIMS_SITEMAP_MAX_JOBS || DEFAULT_SITEMAP_MAX_JOBS))).jobs;
  }
  const first = parseIcimsSearchPage(html, host);
  const jobs = [...first.jobs];
  for (let page = 1; page < Math.min(first.pageCount, MAX_PAGES_PER_BOARD) && !isScrapeDeadlineReached(); page += 1) {
    const next = parseIcimsSearchPage(await fetchSearchPage(host, page), host);
    if (next.jobs.length === 0) break;
    jobs.push(...next.jobs);
  }
  return name ? jobs.map((job) => ({ ...job, company: name })) : jobs;
}

/** A board's first search page, for the board checks; the total is estimated from its page count. */
export async function fetchIcimsFirstPage(host: string, name?: string): Promise<{ jobs: NormalizedPortalJob[]; total: number }> {
  const html = await fetchSearchPage(host, 0);
  if (isForwardingSearchPage(html)) {
    // A check reads a few of the sitemap's pages, not all of them.
    const read = await fetchIcimsSitemapJobs(host, name, 3);
    return { jobs: read.jobs, total: read.listed };
  }
  const first = parseIcimsSearchPage(html, host);
  const jobs = name ? first.jobs.map((job) => ({ ...job, company: name })) : first.jobs;
  return { jobs, total: first.pageCount > 1 ? first.pageCount * jobs.length : jobs.length };
}

export async function fetchAllIcimsJobs(): Promise<ScrapedJob[]> {
  const hosts = Array.from(new Set([...parseCsvEnv(process.env.ICIMS_TENANTS), ...getDiscoveredCompanySlugs('icims')]
    .map(normalizeIcimsHost)
    .filter((host) => /^[a-z0-9-]+$/.test(host) && isPublicIcimsHost(host))));
  const names = icimsNamedEmployers(readPlatformDiscoveryLines('icims'));
  const jobs = await scrapeBoards({
    source: 'iCIMS',
    boards: hosts,
    concurrency: Number(process.env.ICIMS_CONCURRENCY || DEFAULT_CONCURRENCY),
    requestDelayMs: Number(process.env.ICIMS_REQUEST_DELAY_MS || DEFAULT_REQUEST_DELAY_MS),
    fetchBoard: (host) => fetchIcimsBoard(host, names.get(host)),
  });
  // Streamed: saved as handed back, where the same URL is one row anyway.
  if (isStreamedJobs(jobs)) return jobs;
  const dedup = new Map<string, ScrapedJob>();
  for (const job of jobs) dedup.set(job.source_url, job);
  return Array.from(dedup.values());
}
