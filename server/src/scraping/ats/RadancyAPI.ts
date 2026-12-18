import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { HttpStatusError, normalizeJobsWithCoordinates, parseCsvEnv, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { emitPartialScrapedJobs, getScrapeHttpCacheSettings, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isRobotsDisallowedError } from '../core/httpCache/ScraperHttpErrors.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';
import { readPageDirectives } from '../core/pageSignals/PageDirectives.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { touchScrapedJobKeys } from '../db/ScrapedJobsDb.js';
import { mapEmployerSitePosting, type EmployerSite } from './EmployerSitesAPI.js';

// Radancy (TalentBrew) career sites: large employers' own job sites (jobs.chipotle.com, careers.unitedhealthgroup.com,
// jobs.spectrum.com), often the only public route to jobs whose applications go through a chat assistant or a hidden
// tracking system. Their robots.txt disallows the search (/search-jobs/) but not the job pages, and each site's
// sitemap.xml lists every job page (/job/{place}/{title}/{companyId}/{jobId}) for search engines; a job page carries a
// schema.org JobPosting. Pages are large (~370 KB), so they skip the HTTP cache: a run reads the job pages that are new
// to us or last read over RADANCY_REREAD_DAYS ago (up to RADANCY_MAX_PAGES_PER_SITE a site, one page at a time per
// site), remembers each in cache/radancy-postings.json, and marks pages still listed and open as seen without reading
// them again. A page marked noindex is left out. Sites: `host|name` lines in data/ats-discovery/radancy.txt (or
// RADANCY_SITES, which then replaces the list); the name is ours, reviewed, since pages name hospitals and brands.

const COMPONENT = 'Radancy';
const DEFAULT_MAX_PAGES_PER_SITE = 3_000;
const DEFAULT_REREAD_DAYS = 30;
const DEFAULT_PAGE_DELAY_MS = 1_000;
const SITE_CONCURRENCY = 4;
const MAX_SUB_SITEMAPS = 50;
const SAVE_EVERY = 500;
const EMIT_EVERY = 200;
const TOUCH_BATCH = 5_000;
// A page that hasn't answered in this long is given up on, whatever its own time limits (2026-10-10: in the busy server a
// site's walk stopped at its first job page and never logged a request; the same pages read in ~1 s from a fresh process).
const PAGE_HARD_LIMIT_MS = 90_000;
// Sitemaps are 1-5 MB, and the busy server takes minutes over a body that size (both stopped at 90 s, 2026-10-10).
const SITEMAP_HARD_LIMIT_MS = 300_000;
const PROGRESS_EVERY = 100;
const DAY_MS = 24 * 60 * 60 * 1000;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_STATE_FILE = path.resolve(moduleDir, '../../../cache/radancy-postings.json');

export interface RadancySite {
  host: string;
  name: string;
}

interface PageState {
  /** When the page was last read (ms). */
  readAt: number;
  open: boolean;
}

interface RadancyState {
  /** Job page URL -> what its last read found. */
  pages: Record<string, PageState>;
}

export function parseRadancySiteLine(line: string): RadancySite | null {
  const [host, ...nameParts] = line.split('|').map((part) => part.trim());
  const name = nameParts.join('|');
  return /^[a-z0-9.-]+\.[a-z]{2,}$/i.test(host ?? '') && name ? { host: host.toLowerCase(), name } : null;
}

function getSites(): RadancySite[] {
  const parse = (lines: string[]) => lines.map(parseRadancySiteLine).filter((site): site is RadancySite => site !== null);
  const only = parse(parseCsvEnv(process.env.RADANCY_SITES));
  const sites = only.length > 0 ? only : parse(readPlatformDiscoveryLines('radancy'));
  return Array.from(new Map(sites.map((site) => [site.host, site])).values());
}

/** Job pages a sitemap lists on the site's own host (each job once, by its id), and the sitemaps it points to. */
export function readRadancySitemap(host: string, xml: string): { jobs: string[]; sitemaps: string[] } {
  const sitemaps = Array.from(xml.matchAll(/<sitemap>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi), (match) => match[1]);
  const jobs = new Map<string, string>();
  for (const [, loc] of xml.matchAll(/<url>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi)) {
    let url: URL;
    try {
      url = new URL(loc.replace(/&amp;/g, '&'));
    } catch {
      continue;
    }
    if (url.host.toLowerCase() !== host || !/\/job\//.test(url.pathname)) continue;
    // /job/{place}/{title}/{companyId}/{jobId}: the same job may be listed under two places or titles.
    const id = url.pathname.match(/\/(\d+)\/(\d+)\/?$/)?.slice(1).join('/') ?? url.pathname;
    if (!jobs.has(id)) jobs.set(id, url.href);
  }
  return { jobs: [...jobs.values()], sitemaps };
}

function stateFile(): string {
  return process.env.RADANCY_STATE_FILE || DEFAULT_STATE_FILE;
}

async function loadState(): Promise<RadancyState> {
  try {
    const parsed = JSON.parse(await readFile(stateFile(), 'utf8')) as Partial<RadancyState>;
    return { pages: parsed.pages ?? {} };
  } catch {
    return { pages: {} };
  }
}

async function saveState(state: RadancyState): Promise<void> {
  const file = stateFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(state), 'utf8');
  await rename(`${file}.tmp`, file);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
}

async function fetchText(url: string, limitMs = PAGE_HARD_LIMIT_MS): Promise<{ status: number; text: string; finalUrl: string; xRobotsTag: string | null }> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const read = (async () => {
    const response = await scraperFetch(url, {
      method: 'GET',
      signal: AbortSignal.any([AbortSignal.timeout(Math.max(60_000, limitMs - 30_000)), controller.signal]),
      headers: { Accept: 'text/html,application/xhtml+xml,application/xml' },
    }, { noStore: true });
    const ok = response.ok;
    return { status: response.status, text: ok ? await response.text() : '', finalUrl: response.url || url, xRobotsTag: response.headers.get('x-robots-tag') };
  })();
  const limit = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error(`no answer in ${limitMs / 1000} s: ${url}`));
    }, limitMs);
  });
  try {
    return await Promise.race([read, limit]);
  } finally {
    clearTimeout(timer);
    read.catch(() => undefined);
  }
}

/** Every job page the site's sitemap lists (following a sitemap index one level down); complete: no part failed. */
async function listJobPages(site: RadancySite): Promise<{ jobs: string[]; complete: boolean }> {
  const index = await fetchText(`https://${site.host}/sitemap.xml`, SITEMAP_HARD_LIMIT_MS);
  if (index.status !== 200) throw new HttpStatusError(index.status, `https://${site.host}/sitemap.xml`, 'sitemap');
  const first = readRadancySitemap(site.host, index.text);
  const jobs = [...first.jobs];
  let complete = first.sitemaps.length <= MAX_SUB_SITEMAPS;
  for (const sitemap of first.sitemaps.slice(0, MAX_SUB_SITEMAPS)) {
    const part = await fetchText(sitemap, SITEMAP_HARD_LIMIT_MS).catch(() => null);
    if (part?.status === 200) jobs.push(...readRadancySitemap(site.host, part.text).jobs);
    else complete = false;
  }
  return { jobs: [...new Set(jobs)], complete };
}

export interface RadancyRunOptions {
  nowMs?: number;
  maxPagesPerSite?: number;
  rereadDays?: number;
  pageDelayMs?: number;
}

/** A job from a job page; null for a page without a posting, a closed one, or one marked noindex. */
export function readRadancyJobPage(site: RadancySite, url: string, html: string, xRobotsTag: string | null, nowMs = Date.now()): NormalizedPortalJob | null {
  if (readPageDirectives(xRobotsTag, html, nowMs).noindex) return null;
  const posting = readJobPostingNode(html);
  if (!posting) return null;
  const employerSite: EmployerSite = { indexUrl: `https://${site.host}/`, pathPrefix: '/job/', name: site.name };
  const job = mapEmployerSitePosting(employerSite, url, posting, nowMs);
  return job ? { ...job, tags: ['Employer site', 'Radancy'] } : null;
}

export async function fetchAllRadancyJobs(options: RadancyRunOptions = {}): Promise<ScrapedJob[]> {
  const nowMs = options.nowMs ?? Date.now();
  const componentName = getScrapeHttpCacheSettings()?.componentName ?? COMPONENT;
  const maxPages = options.maxPagesPerSite ?? Number(process.env.RADANCY_MAX_PAGES_PER_SITE || DEFAULT_MAX_PAGES_PER_SITE);
  const rereadMs = (options.rereadDays ?? Number(process.env.RADANCY_REREAD_DAYS || DEFAULT_REREAD_DAYS)) * DAY_MS;
  const pageDelayMs = options.pageDelayMs ?? Number(process.env.RADANCY_PAGE_DELAY_MS ?? DEFAULT_PAGE_DELAY_MS);
  const sites = getSites();
  const state = await loadState();
  const found: ScrapedJob[] = [];
  let pending: NormalizedPortalJob[] = [];
  let readSinceSave = 0;
  const problems: string[] = [];
  let left = 0;

  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates(COMPONENT, pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };

  const runSite = async (site: RadancySite) => {
    let listed: string[];
    let complete: boolean;
    try {
      ({ jobs: listed, complete } = await listJobPages(site));
    } catch (error) {
      problems.push(`${site.host}: ${String(error)}`);
      return;
    }
    // Pages still listed and open, read recently: still open, so marked seen. The rest are read, new ones first.
    const fresh: string[] = [];
    const toRead: string[] = [];
    for (const url of listed) {
      const known = state.pages[url];
      if (!known) toRead.push(url);
      else if (nowMs - known.readAt >= rereadMs) toRead.push(url);
      else if (known.open) fresh.push(url);
    }
    toRead.sort((a, b) => Number(Boolean(state.pages[a])) - Number(Boolean(state.pages[b])));
    for (let start = 0; start < fresh.length; start += TOUCH_BATCH) {
      const keys = fresh.slice(start, start + TOUCH_BATCH).map((url) => buildScrapedJobKey({ source: COMPONENT, source_url: url } as ScrapedJob));
      touchScrapedJobKeys(componentName, keys);
    }
    let read = 0;
    let opened = 0;
    let failed = 0;
    scrapeLog.info(`[Radancy] ${site.host}: ${listed.length} listed, ${fresh.length} still open, reading up to ${Math.min(maxPages, toRead.length)} of ${toRead.length}.`);
    for (const url of toRead.slice(0, maxPages)) {
      if (isScrapeDeadlineReached()) break;
      try {
        const page = await fetchText(url);
        // Keyed by the listed address, which marks it seen on later runs, wherever the page redirected.
        const job = page.status === 200 ? readRadancyJobPage(site, url, page.text, page.xRobotsTag, nowMs) : null;
        state.pages[url] = { readAt: nowMs, open: Boolean(job) };
        if (job) {
          pending.push(job);
          opened += 1;
        }
      } catch (error) {
        // robots.txt refusing a job page (or unreachable) refuses the site's pages this run; so does a site cooling us down.
        if (isRobotsDisallowedError(error) || isRateLimitedScrapeError(error)) {
          problems.push(`${site.host}: ${String(error)}`);
          break;
        }
        failed += 1;
        if (failed <= 3) scrapeLog.warn(`[Radancy] ${site.host}: ${String(error)}`);
      }
      read += 1;
      if (read % PROGRESS_EVERY === 0) scrapeLog.info(`[Radancy] ${site.host}: read ${read} (${opened} open, ${failed} failed).`);
      readSinceSave += 1;
      if (pending.length >= EMIT_EVERY) await flush();
      if (readSinceSave >= SAVE_EVERY) {
        readSinceSave = 0;
        await saveState(state);
      }
      await sleep(pageDelayMs);
    }
    // Pages no longer listed have closed: forget them (unless part of the sitemap couldn't be read).
    if (complete) {
      const listedSet = new Set(listed);
      const prefix = `https://${site.host}/`;
      for (const url of Object.keys(state.pages)) if (url.startsWith(prefix) && !listedSet.has(url)) delete state.pages[url];
    }
    left += Math.max(0, toRead.length - read);
    scrapeLog.info(`[Radancy] ${site.host}: ${listed.length} listed, ${fresh.length} still open (not read again), read ${read} (${opened} open, ${failed} failed), ${Math.max(0, toRead.length - read)} left for later.`);
  };

  const queue = [...sites];
  await Promise.all(Array.from({ length: Math.min(SITE_CONCURRENCY, queue.length) }, async () => {
    for (let site = queue.shift(); site; site = queue.shift()) await runSite(site);
  }));
  await flush();
  await saveState(state);

  if (problems.length > 0) scrapeLog.warn(`[Radancy] ${problems.length} site(s) stopped early: ${problems.slice(0, 5).join('; ')}`);
  if (left > 0 || isScrapeDeadlineReached()) reportScrapeIncomplete(`${left} job page(s) left for the next run`);
  return found;
}
