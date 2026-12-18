import { readFileSync, renameSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, parseCsvEnv, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { schemaOrgMeta, schemaOrgSalary } from '../core/SchemaOrgJobPosting.js';
import { scrapeBoards } from '../core/BoardScrapeRunner.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';
import { readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { cacheScopeForDays } from '../core/httpCache/ScraperHttpCachePolicy.js';

// Employers' own career sites, run on no applicant tracking system we read through its API. The careers
// page links to the job pages, and each job page carries a schema.org JobPosting: the structured data
// employers publish so search engines can list their jobs. Only pages with that markup become jobs, so
// only what the employer itself marks as a job posting is read. Every request goes through scraperFetch
// (our User-Agent, robots.txt, Content-Signal), one page at a time per site, and the page checks read
// each job page for noindex and the employer's own terms (EMPLOYER_SITE_SOURCES). Sites:
// `careersPageUrl|jobPathPrefix|name` lines in data/ats-discovery/employersites.txt (found by reading
// employers' careers pages for job pages with that markup), or EMPLOYER_SITES (which then replaces the
// list). A careers page that is a sitemap (.xml) is read for its <loc> entries instead of its links.

const DEFAULT_CONCURRENCY = 6;
const DEFAULT_PAGE_DELAY_MS = 1_000;
const DEFAULT_MAX_JOBS_PER_SITE = 150;
/** A posting that gives no closing date is dropped once it is this old. */
const MAX_AGE_DAYS = 180;
const DAY_MS = 24 * 60 * 60 * 1000;

export interface EmployerSite {
  /** The careers page that lists the jobs (or a sitemap of them). */
  indexUrl: string;
  /**
   * Job pages' paths start with this (e.g. "/careers/job/"); empty for any link on the site. A value starting with "~" is a
   * regular expression the path must match instead, for sites whose job pages share no prefix (rexx: "~-j\\d+\\.html$").
   */
  pathPrefix: string;
  name: string;
  /** Job pages read from this site a run, when it isn't the default 150 (a big employer's own site: `...|Name|1500`). */
  maxJobs?: number;
}

type Loose = Record<string, unknown>;

/** Whether a site's job-path field is a valid "~regex" pattern. */
function isPathPattern(value: string): boolean {
  if (!value.startsWith('~') || value.length < 2) return false;
  try {
    new RegExp(value.slice(1));
    return true;
  } catch {
    return false;
  }
}

function matchesJobPath(site: EmployerSite, pathname: string): boolean {
  if (!site.pathPrefix) return true;
  return site.pathPrefix.startsWith('~') ? new RegExp(site.pathPrefix.slice(1)).test(pathname) : pathname.startsWith(site.pathPrefix);
}

export function parseEmployerSiteLine(line: string): EmployerSite | null {
  const [indexUrl, pathPrefix = '', ...nameParts] = line.split('|').map((part) => part.trim());
  // A last field of digits after the name is the site's own job-page limit.
  const maxJobs = nameParts.length > 1 && /^\d+$/.test(nameParts[nameParts.length - 1]) ? Number(nameParts.pop()) : undefined;
  const name = nameParts.join('|');
  try {
    const url = new URL(indexUrl);
    if (!/^https?:$/.test(url.protocol) || !name) return null;
    return {
      indexUrl: url.href,
      pathPrefix: pathPrefix.startsWith('/') || isPathPattern(pathPrefix) ? pathPrefix : '',
      name,
      ...(maxJobs ? { maxJobs } : {}),
    };
  } catch {
    return null;
  }
}

function getSites(): EmployerSite[] {
  const parse = (lines: string[]) => lines.map(parseEmployerSiteLine).filter((site): site is EmployerSite => site !== null);
  const only = parse(parseCsvEnv(process.env.EMPLOYER_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('employersites'));
  return Array.from(new Map(sites.map((site) => [site.indexUrl, site])).values());
}

// A search page is a path ending in /search; some sites keep their postings below one (PetVet: /careers/search/{id}/).
const NOT_A_JOB = /\.(?:pdf|docx?|jpe?g|png|gif|svg|zip|css|js|xml|ics)(?:$|\?)|\/(?:apply|login|signin|register|account|feed|rss|tag|category|author|page\/\d+)(?:\/|$)|\/search\/?(?:$|\?)|[?&](?:page|sort|filter|lang)=/i;

/** The job pages a careers page links to: same host, under the site's job path, each once, in page order. */
const TRACKING_PARAM = /^(?:career_page_search|utm_[a-z]+)$/i;

export function jobLinks(site: EmployerSite, html: string, pageUrl = site.indexUrl): string[] {
  const index = new URL(pageUrl);
  const found = new Set<string>();
  const hrefs = pageUrl.endsWith('.xml') || /<urlset[\s>]/i.test(html)
    ? Array.from(html.matchAll(/<loc>\s*([^<\s]+)\s*<\/loc>/gi), (match) => match[1])
    : Array.from(html.matchAll(/<a\b[^>]*\bhref\s*=\s*["']([^"'#]+)["']/gi), (match) => match[1].replace(/&amp;/g, '&'));
  for (const href of hrefs) {
    let url: URL;
    try {
      url = new URL(href, index);
    } catch {
      continue;
    }
    // The same site with or without "www." (a www sitemap listing bare-domain pages, or the other way round) counts as its own.
    if (url.host.replace(/^www\./, '') !== index.host.replace(/^www\./, '') || !/^https?:$/.test(url.protocol)) continue;
    url.hash = '';
    // Tracking parameters make one posting look like several (onlyfy adds ?career_page_search=page%3D2 to page 2's links).
    for (const key of [...url.searchParams.keys()]) if (TRACKING_PARAM.test(key)) url.searchParams.delete(key);
    if (url.pathname.replace(/\/$/, '') === index.pathname.replace(/\/$/, '') && url.search === index.search) continue;
    if (!matchesJobPath(site, url.pathname)) continue;
    if (NOT_A_JOB.test(url.pathname + url.search)) continue;
    found.add(url.href);
  }
  return [...found];
}

export function text(value: unknown): string {
  return typeof value === 'string' ? value.replace(/\s+/g, ' ').trim() : typeof value === 'number' ? String(value) : '';
}

const NAMED_ENTITIES: Record<string, string> = { lt: '<', gt: '>', quot: '"', apos: "'", nbsp: ' ', ndash: '–', mdash: '—', rsquo: '’', lsquo: '‘', rdquo: '”', ldquo: '“', hellip: '…' };

/** HTML entities in JSON-LD text, which sites often escape twice ("&amp;#8211;"). */
export function decodeEntities(value: string): string {
  let text = value;
  for (let pass = 0; pass < 2; pass += 1) {
    text = text.replace(/&(?:#(\d+)|#x([0-9a-f]+)|([a-z]+));/gi, (match, dec, hex, name) => {
      if (dec) return String.fromCodePoint(Number(dec));
      if (hex) return String.fromCodePoint(parseInt(hex, 16));
      return name.toLowerCase() === 'amp' ? '&' : NAMED_ENTITIES[name.toLowerCase()] ?? match;
    });
  }
  return text;
}

function employmentType(value: unknown): string {
  const raw = (Array.isArray(value) ? value.map(text).join(' ') : text(value)).toLowerCase();
  if (/part/.test(raw)) return 'Part-time';
  if (/contract|contractor/.test(raw)) return 'Contract';
  if (/temp|seasonal/.test(raw)) return 'Temporary';
  if (/intern/.test(raw)) return 'Internship';
  if (/volunteer/.test(raw)) return 'Volunteer';
  return 'Full-time';
}

export function places(jobLocation: unknown): string[] {
  const list = Array.isArray(jobLocation) ? jobLocation : jobLocation ? [jobLocation] : [];
  return list.map((place) => {
    const address = (place as Loose)?.address as Loose | string | undefined;
    if (typeof address === 'string') return text(address);
    const country = address?.addressCountry;
    return [address?.addressLocality, address?.addressRegion, typeof country === 'object' ? (country as Loose)?.name : country]
      .map(text).filter(Boolean).join(', ');
  }).filter(Boolean);
}

/** A job from a job page's JobPosting; null when it has no title or has closed. */
// Standing "send us your CV" postings, talent pools and Japanese "casual chat" entries (カジュアル面談) aren't openings, though
// some sites mark them up as JobPostings (onlyfy's and d.vinci's Initiativbewerbung, 2026-10-10).
const NOT_AN_OPENING_TITLE = /initiativbewerbung|unsolicited application|open application|spontaneous application|candidature spontan|talent\s*pool|talent\s*community|カジュアル面談|인재\s*풀/i;

export function mapEmployerSitePosting(site: EmployerSite, pageUrl: string, posting: Loose, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = decodeEntities(text(posting.title));
  if (!title || NOT_AN_OPENING_TITLE.test(title)) return null;
  const validThroughMs = Date.parse(text(posting.validThrough));
  if (Number.isFinite(validThroughMs) && validThroughMs < nowMs - DAY_MS) return null;
  const postedMs = Date.parse(text(posting.datePosted));
  if (!Number.isFinite(validThroughMs) && Number.isFinite(postedMs) && postedMs < nowMs - MAX_AGE_DAYS * DAY_MS) return null;
  const where = [...new Set(places(posting.jobLocation))];
  const isRemote = /telecommute/i.test(text(posting.jobLocationType));
  return {
    title,
    // Our reviewed name for the employer: pages differ in how they spell their own.
    company: site.name,
    location: where.slice(0, 3).join('; ') || (isRemote ? 'Remote' : 'Unknown'),
    remote: isRemote ? 'Remote' : 'Unknown',
    type: employmentType(posting.employmentType),
    sourceUrl: pageUrl,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    description: decodeEntities(text(posting.description)),
    tags: ['Employer site'],
    ...postedSalary(schemaOrgSalary(posting.baseSalary)),
    meta: schemaOrgMeta(posting),
  };
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export async function fetchHtml(url: string, days: number): Promise<{ html: string; url: string; fromCache: boolean } | null> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(45_000),
    headers: { Accept: 'text/html,application/xhtml+xml,application/xml' },
  }, { cacheScope: cacheScopeForDays(days) });
  if (response.status === 404 || response.status === 410) return null;
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  return { html: await response.text(), url: response.url || url, fromCache: response.fromCache };
}

// A gzipped sitemap (.xml.gz) is read as bytes and unpacked; the HTTP cache keeps text, so it isn't stored.
export async function fetchIndexPage(url: string): Promise<{ html: string; url: string; fromCache: boolean } | null> {
  if (!/\.gz(?:$|\?)/i.test(url)) return fetchHtml(url, 1);
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(120_000),
    headers: { Accept: 'application/xml,application/x-gzip,*/*' },
  }, { noStore: true });
  if (response.status === 404 || response.status === 410) return null;
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const bytes = Buffer.from(await readBodyWithin(response, 120_000));
  const xml = (bytes[0] === 0x1f && bytes[1] === 0x8b ? gunzipSync(bytes) : bytes).toString('utf8');
  return { html: xml, url: response.url || url, fromCache: false };
}

const JOB_SITEMAP = /job|career|vacanc|vacature|stelle|offre|emploi|empleo|vaga|position|opening|posting|recruit/i;
const MAX_CHILD_SITEMAPS = 5;

/** The sitemaps a sitemap index lists that hold job pages: the job-named ones, or all of them when there are only a few. */
export function sitemapChildren(xml: string): string[] {
  if (!/<sitemapindex[\s>]/i.test(xml)) return [];
  const all = Array.from(xml.matchAll(/<sitemap>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi), (match) => match[1].replace(/&amp;/g, '&'));
  const jobby = all.filter((url) => JOB_SITEMAP.test(url));
  return (jobby.length > 0 ? jobby : all.length <= MAX_CHILD_SITEMAPS ? all : []).slice(0, MAX_CHILD_SITEMAPS);
}

/** The job links a site lists: from its careers page or sitemap, or from the job sitemaps a sitemap index names. */
export async function siteJobLinks(site: EmployerSite, index: { html: string; url: string }): Promise<string[]> {
  const children = sitemapChildren(index.html);
  if (children.length === 0) return jobLinks(site, index.html, index.url);
  const links = new Set<string>();
  for (const child of children) {
    const page = await fetchIndexPage(child).catch(() => null);
    if (page) for (const link of jobLinks(site, page.html, page.url)) links.add(link);
  }
  return [...links];
}

async function fetchSite(site: EmployerSite): Promise<NormalizedPortalJob[]> {
  const index = await fetchIndexPage(site.indexUrl);
  if (!index) throw new HttpStatusError(404, site.indexUrl, 'Not Found');
  const maxJobs = site.maxJobs ?? Number(process.env.EMPLOYER_SITES_MAX_JOBS_PER_SITE || DEFAULT_MAX_JOBS_PER_SITE);
  const delayMs = Number(process.env.EMPLOYER_SITES_PAGE_DELAY_MS || DEFAULT_PAGE_DELAY_MS);
  const jobs: NormalizedPortalJob[] = [];
  const seen = new Set<string>();
  for (const link of (await siteJobLinks(site, index)).slice(0, maxJobs)) {
    let page: { html: string; url: string; fromCache: boolean } | null;
    try {
      page = await fetchHtml(link, 3);
    } catch {
      await sleep(delayMs);
      continue;
    }
    // One request a second to the site; pages replayed from the cache don't wait (2026-10-10: waiting before every page,
    // cached or not, kept a run of ~3k pages past the five-minute limit, so sites late in the list were never reached).
    if (!page?.fromCache) await sleep(delayMs);
    if (!page || seen.has(page.url)) continue;
    seen.add(page.url);
    const posting = readJobPostingNode(page.html);
    const job = posting ? mapEmployerSitePosting(site, page.url, posting) : null;
    if (job) jobs.push(job);
  }
  return jobs;
}

// When each site was last tried (cache/employersites-progress.json), so a run starts with the sites tried longest ago. A
// run takes hours on the busy server and every restart ends it, so starting from the top of the list each time left the
// sites at its end unread for days (2026-10-10: ~1,000 of 2,018 a run; none of the lines added that day reached).
const PROGRESS_FILE = process.env.EMPLOYER_SITES_PROGRESS_FILE
  || path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../../cache/employersites-progress.json');
const SAVE_PROGRESS_EVERY = 10;

function loadLastTried(): Record<string, number> {
  try {
    const saved = JSON.parse(readFileSync(PROGRESS_FILE, 'utf8')) as { lastTried?: Record<string, number> };
    return saved.lastTried ?? {};
  } catch {
    return {};
  }
}

function saveLastTried(lastTried: Record<string, number>): void {
  try {
    writeFileSync(`${PROGRESS_FILE}.tmp`, JSON.stringify({ lastTried }));
    renameSync(`${PROGRESS_FILE}.tmp`, PROGRESS_FILE);
  } catch {
    // The order only falls back to the list's own next run.
  }
}

/** The domain a site's requests are paced under: a platform's (applicantstack.com, onlyfy.jobs), else the site's own. */
export function pacingGroup(site: EmployerSite): string {
  return new URL(site.indexUrl).hostname.toLowerCase().split('.').slice(-2).join('.');
}

/**
 * Sites never tried first, then the ones tried longest ago. Sites tried equally long ago take turns by platform: the list
 * keeps a platform's sites together, and six workers all on one platform wait on its shared pace (2026-10-10: ~550
 * ApplicantStack sites an hour at 300 ms a request, while other hosts sat idle).
 */
export function orderByLastTried(sites: EmployerSite[], lastTried: Record<string, number>): EmployerSite[] {
  const seenInGroup = new Map<string, number>();
  return sites
    .map((site, index) => {
      const group = pacingGroup(site);
      const turn = seenInGroup.get(group) ?? 0;
      seenInGroup.set(group, turn + 1);
      return { site, index, turn, at: lastTried[site.indexUrl] ?? 0 };
    })
    .sort((a, b) => a.at - b.at || a.turn - b.turn || a.index - b.index)
    .map((entry) => entry.site);
}

export async function fetchAllEmployerSitesJobs(): Promise<ScrapedJob[]> {
  const sites = getSites();
  const saved = loadLastTried();
  // Sites no longer listed are forgotten.
  const lastTried: Record<string, number> = Object.fromEntries(sites.filter((site) => saved[site.indexUrl]).map((site) => [site.indexUrl, saved[site.indexUrl]]));
  let tried = 0;
  try {
    return await scrapeBoards({
      source: 'EmployerSites',
      boards: orderByLastTried(sites, lastTried),
      describeBoard: (site) => site.indexUrl,
      concurrency: Number(process.env.EMPLOYER_SITES_CONCURRENCY || DEFAULT_CONCURRENCY),
      fetchBoard: async (site) => {
        try {
          return await fetchSite(site);
        } finally {
          lastTried[site.indexUrl] = Date.now();
          if (++tried % SAVE_PROGRESS_EVERY === 0) saveLastTried(lastTried);
        }
      },
    });
  } finally {
    saveLastTried(lastTried);
  }
}
