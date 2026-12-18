import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { emitPartialScrapedJobs, getScrapeHttpCacheSettings, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isRobotsDisallowedError } from '../core/httpCache/ScraperHttpErrors.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';
import { readPageDirectives } from '../core/pageSignals/PageDirectives.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { touchScrapedJobKeys } from '../db/ScrapedJobsDb.js';
import { mapEmployerSitePosting, type EmployerSite } from './EmployerSitesAPI.js';

// HiringThing career sites: {company}.hiringthing.com, and the same sites under partners' names (verahr-hiring.com for car
// dealers, prismhr-hire.com for PrismHR's clients). Every site's robots.txt names one sitemap index on S3, which lists a
// gzipped sitemap per customer naming its open job pages (/job/{id}/{slug}); a job page carries a schema.org JobPosting with
// the employer's name. The index and the ~2,800 customer sitemaps are read at most once every HIRINGTHING_SITEMAP_HOURS, and
// what they list is kept in cache/hiringthing-postings.json with each job page's last reading. A run reads the job pages that
// are new to us or last read over HIRINGTHING_REREAD_DAYS ago (new ones first, up to HIRINGTHING_MAX_PAGES), at most one
// request a second across the platform (HOST_PACING_RULES), and marks the rest still listed and open as seen. A page marked
// noindex, or without a posting naming its employer, is left out.

const COMPONENT = 'HiringThing';
export const HIRINGTHING_SITEMAP_INDEX = 'https://s3.amazonaws.com/applicant-tracking-production-sitemap-us-east-1/sitemaps/applicant-tracking_sitemap.xml';
const DEFAULT_SITEMAP_HOURS = 20;
const DEFAULT_REREAD_DAYS = 30;
const DEFAULT_MAX_PAGES = 12_000;
const DEFAULT_PAGE_DELAY_MS = 1_000;
const SITEMAP_CONCURRENCY = 4;
const PAGE_CONCURRENCY = 2;
const SAVE_EVERY = 500;
const EMIT_EVERY = 200;
const TOUCH_BATCH = 5_000;
const PROGRESS_EVERY = 500;
// A body that stalls in the busy server is given up on (2026-10-10: Radancy's and CareerPlug's reads sat for many minutes).
const PAGE_HARD_LIMIT_MS = 90_000;
const SITEMAP_BODY_LIMIT_MS = 60_000;
// A site that answered 403 or 429 is left alone this long (one behind a challenge would otherwise stop every run).
const REFUSED_SKIP_DAYS = 7;
const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_STATE_FILE = path.resolve(moduleDir, '../../../cache/hiringthing-postings.json');

interface PageState {
  /** When the page was last read (ms). */
  readAt: number;
  open: boolean;
}

export interface HiringThingState {
  /** When the index and every customer sitemap were last read (ms). */
  sitemapsReadAt: number;
  /** Customer sitemap URL -> the job pages it listed when last read. */
  sitemaps: Record<string, string[]>;
  /** Job page URL -> what its last read found. */
  pages: Record<string, PageState>;
  /** Site host -> when it last answered a job page with 403 or 429 (a challenge, or a request to wait): skipped for a while. */
  refused: Record<string, number>;
}

/** The customer sitemaps a sitemap index lists. */
export function readHiringThingIndex(xml: string): string[] {
  return [...new Set(Array.from(xml.matchAll(/<sitemap>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi), (match) => match[1].replace(/&amp;/g, '&')))];
}

/** The job pages (https://{host}/job/{id}/...) a customer sitemap lists, each job once by host and id. */
export function readHiringThingSitemap(xml: string): string[] {
  const jobs = new Map<string, string>();
  for (const [, loc] of xml.matchAll(/<url>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi)) {
    let url: URL;
    try {
      url = new URL(loc.replace(/&amp;/g, '&'));
    } catch {
      continue;
    }
    const id = url.pathname.match(/^\/job\/(\d+)(?:\/|$)/)?.[1];
    if (url.protocol !== 'https:' || !id) continue;
    const key = `${url.host.toLowerCase()}/${id}`;
    if (!jobs.has(key)) jobs.set(key, `https://${url.host.toLowerCase()}${url.pathname}`);
  }
  return [...jobs.values()];
}

/** A job from a job page; null for a page without a posting naming its employer, a closed one, or one marked noindex. */
export function readHiringThingJobPage(url: string, html: string, xRobotsTag: string | null, nowMs = Date.now()): NormalizedPortalJob | null {
  if (readPageDirectives(xRobotsTag, html, nowMs).noindex) return null;
  const posting = readJobPostingNode(html);
  const organization = posting?.hiringOrganization as { name?: unknown } | undefined;
  const name = String(organization?.name ?? '').replace(/\s+/g, ' ').trim();
  if (!posting || !name) return null;
  const site: EmployerSite = { indexUrl: `${new URL(url).origin}/`, pathPrefix: '/job/', name };
  const job = mapEmployerSitePosting(site, url, posting, nowMs);
  return job ? { ...job, tags: ['Employer site', 'HiringThing'] } : null;
}

function stateFile(): string {
  return process.env.HIRINGTHING_STATE_FILE || DEFAULT_STATE_FILE;
}

async function loadState(): Promise<HiringThingState> {
  try {
    const parsed = JSON.parse(await readFile(stateFile(), 'utf8')) as Partial<HiringThingState>;
    return { sitemapsReadAt: parsed.sitemapsReadAt ?? 0, sitemaps: parsed.sitemaps ?? {}, pages: parsed.pages ?? {}, refused: parsed.refused ?? {} };
  } catch {
    return { sitemapsReadAt: 0, sitemaps: {}, pages: {}, refused: {} };
  }
}

async function saveState(state: HiringThingState): Promise<void> {
  const file = stateFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(state), 'utf8');
  await rename(`${file}.tmp`, file);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
}

/** A sitemap's text: read whole under a deadline, and gunzipped when it's a .gz file (S3 serves those as plain bytes). */
async function fetchSitemap(url: string): Promise<string> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'application/xml,text/xml,*/*' },
  }, { noStore: true });
  if (!response.ok) {
    await response.body?.cancel().catch(() => undefined);
    throw new HttpStatusError(response.status, url, response.statusText);
  }
  const bytes = Buffer.from(await readBodyWithin(response, SITEMAP_BODY_LIMIT_MS));
  return (bytes[0] === 0x1f && bytes[1] === 0x8b ? gunzipSync(bytes) : bytes).toString('utf8');
}

async function fetchPage(url: string): Promise<{ status: number; text: string; xRobotsTag: string | null }> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(PAGE_HARD_LIMIT_MS - 30_000),
    headers: { Accept: 'text/html,application/xhtml+xml' },
  }, { noStore: true });
  if (!response.ok) {
    await response.body?.cancel().catch(() => undefined);
    return { status: response.status, text: '', xRobotsTag: null };
  }
  const text = new TextDecoder().decode(await readBodyWithin(response, PAGE_HARD_LIMIT_MS - 30_000));
  return { status: response.status, text, xRobotsTag: response.headers.get('x-robots-tag') };
}

/**
 * Reads the index and every customer sitemap again; a sitemap that can't be read keeps what it listed before. Returns null
 * (and changes nothing) when the index itself can't be read.
 */
async function refreshSitemaps(state: HiringThingState, nowMs: number): Promise<{ read: number; failed: number } | null> {
  let customers: string[];
  try {
    customers = readHiringThingIndex(await fetchSitemap(HIRINGTHING_SITEMAP_INDEX));
  } catch (error) {
    scrapeLog.warn(`[HiringThing] sitemap index unreadable: ${String(error)}`);
    return null;
  }
  if (customers.length === 0) return null;
  const next: Record<string, string[]> = {};
  let read = 0;
  let failed = 0;
  const queue = [...customers];
  await Promise.all(Array.from({ length: SITEMAP_CONCURRENCY }, async () => {
    for (let url = queue.shift(); url; url = queue.shift()) {
      if (isScrapeDeadlineReached()) {
        if (state.sitemaps[url]) next[url] = state.sitemaps[url];
        continue;
      }
      try {
        next[url] = readHiringThingSitemap(await fetchSitemap(url));
        read += 1;
      } catch (error) {
        failed += 1;
        if (state.sitemaps[url]) next[url] = state.sitemaps[url];
        if (failed <= 3) scrapeLog.warn(`[HiringThing] ${url}: ${String(error)}`);
      }
    }
  }));
  state.sitemaps = next;
  // Read in full (or nearly): the next refresh waits its turn. Otherwise the next run tries again.
  if (customers.length - read <= customers.length * 0.05) state.sitemapsReadAt = nowMs;
  return { read, failed };
}

export interface HiringThingRunOptions {
  nowMs?: number;
  maxPages?: number;
  rereadDays?: number;
  sitemapHours?: number;
  pageDelayMs?: number;
}

export async function fetchAllHiringThingJobs(options: HiringThingRunOptions = {}): Promise<ScrapedJob[]> {
  const nowMs = options.nowMs ?? Date.now();
  const componentName = getScrapeHttpCacheSettings()?.componentName ?? COMPONENT;
  const maxPages = options.maxPages ?? Number(process.env.HIRINGTHING_MAX_PAGES || DEFAULT_MAX_PAGES);
  const rereadMs = (options.rereadDays ?? Number(process.env.HIRINGTHING_REREAD_DAYS || DEFAULT_REREAD_DAYS)) * DAY_MS;
  const sitemapMs = (options.sitemapHours ?? Number(process.env.HIRINGTHING_SITEMAP_HOURS || DEFAULT_SITEMAP_HOURS)) * HOUR_MS;
  const pageDelayMs = options.pageDelayMs ?? Number(process.env.HIRINGTHING_PAGE_DELAY_MS ?? DEFAULT_PAGE_DELAY_MS);
  const state = await loadState();

  if (nowMs - state.sitemapsReadAt >= sitemapMs || Object.keys(state.sitemaps).length === 0) {
    const refreshed = await refreshSitemaps(state, nowMs);
    if (refreshed) scrapeLog.info(`[HiringThing] ${refreshed.read} customer sitemap(s) read, ${refreshed.failed} unreadable.`);
    await saveState(state);
  }

  // Pages no longer in any sitemap have closed: forget them.
  const listed = new Set(Object.values(state.sitemaps).flat());
  for (const url of Object.keys(state.pages)) if (!listed.has(url)) delete state.pages[url];

  // Pages still listed and open, read recently: still open, so marked seen. The rest are read, new ones first.
  const fresh: string[] = [];
  const unread: string[] = [];
  const stale: string[] = [];
  for (const url of listed) {
    const known = state.pages[url];
    if (!known) unread.push(url);
    else if (nowMs - known.readAt >= rereadMs) stale.push(url);
    else if (known.open) fresh.push(url);
  }
  for (let start = 0; start < fresh.length; start += TOUCH_BATCH) {
    const keys = fresh.slice(start, start + TOUCH_BATCH).map((url) => buildScrapedJobKey({ source: COMPONENT, source_url: url } as ScrapedJob));
    touchScrapedJobKeys(componentName, keys);
  }
  for (const [host, at] of Object.entries(state.refused)) if (nowMs - at >= REFUSED_SKIP_DAYS * DAY_MS) delete state.refused[host];
  const toRead = [...unread, ...stale].filter((url) => !state.refused[new URL(url).host]);
  scrapeLog.info(`[HiringThing] ${listed.size} job page(s) listed, ${fresh.length} still open, reading up to ${Math.min(maxPages, toRead.length)} of ${toRead.length}.`);

  const found: ScrapedJob[] = [];
  let pending: NormalizedPortalJob[] = [];
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates(COMPONENT, pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };

  let read = 0;
  let opened = 0;
  let failed = 0;
  let readSinceSave = 0;
  const refusedHosts = new Set<string>();
  let cooledDown = false;
  const queue = toRead.slice(0, maxPages);
  await Promise.all(Array.from({ length: PAGE_CONCURRENCY }, async () => {
    for (let url = queue.shift(); url; url = queue.shift()) {
      if (isScrapeDeadlineReached() || cooledDown) break;
      const host = new URL(url).host;
      if (refusedHosts.has(host)) continue;
      try {
        const page = await fetchPage(url);
        // Keyed by the listed address, which marks it seen on later runs, wherever the page redirected.
        const job = page.status === 200 ? readHiringThingJobPage(url, page.text, page.xRobotsTag, nowMs) : null;
        state.pages[url] = { readAt: nowMs, open: Boolean(job) };
        if (job) {
          pending.push(job);
          opened += 1;
        }
      } catch (error) {
        failed += 1;
        if (failed <= 5) scrapeLog.warn(`[HiringThing] ${String(error)}`);
        // A 403 or 429 cools down the whole platform's domain (a site behind a challenge answers 403), so the run stops, the
        // rest wait for the next one, and that site is skipped for REFUSED_SKIP_DAYS; robots.txt refusing a page refuses that
        // site's pages this run.
        if (isRateLimitedScrapeError(error)) {
          cooledDown = true;
          state.refused[host] = nowMs;
        } else if (isRobotsDisallowedError(error)) refusedHosts.add(host);
      }
      read += 1;
      readSinceSave += 1;
      if (read % PROGRESS_EVERY === 0) scrapeLog.info(`[HiringThing] read ${read} (${opened} open, ${failed} failed).`);
      if (pending.length >= EMIT_EVERY) await flush();
      if (readSinceSave >= SAVE_EVERY) {
        readSinceSave = 0;
        await saveState(state);
      }
      await sleep(pageDelayMs);
    }
  }));
  await flush();
  await saveState(state);

  const left = Math.max(0, toRead.length - read);
  scrapeLog.info(`[HiringThing] read ${read} (${opened} open, ${failed} failed), ${left} left for later${refusedHosts.size ? `; ${refusedHosts.size} site(s) refused us` : ''}${cooledDown ? '; stopped: the platform asked us to wait' : ''}.`);
  if (left > 0 || isScrapeDeadlineReached()) reportScrapeIncomplete(`${left} job page(s) left for the next run`);
  return found;
}
