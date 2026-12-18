import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { readPlatformDiscoveryLines } from '../core/CompanySlugDiscovery.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { emitPartialScrapedJobs, getScrapeHttpCacheSettings, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { isRateLimitedScrapeError, readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isRobotsDisallowedError } from '../core/httpCache/ScraperHttpErrors.js';
import { readJobPostingNode } from '../core/pageSignals/JobPostingData.js';
import { readPageDirectives } from '../core/pageSignals/PageDirectives.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { touchScrapedJobKeys } from '../db/ScrapedJobsDb.js';
import { mapEmployerSitePosting, type EmployerSite } from './EmployerSitesAPI.js';

// Softgarden career sites ({customer}.softgarden.io; mostly German, Austrian and Swiss employers). Each site's robots.txt
// allows its job pages (/job/{id}/{slug}; it closes /api/, /apply/ and the HR pages), its sitemap.xml lists them, and a job
// page carries a schema.org JobPosting naming the employer. The sites are `customer` lines in
// data/ats-discovery/softgarden.txt, or SOFTGARDEN_SITES (comma-separated, which then replaces the list). A site's sitemap
// is read at most once every SOFTGARDEN_SITEMAP_HOURS (each site keeps its own time, so a run cut short resumes where it
// stopped), and what they list is kept in cache/softgarden-postings.json with each job page's last reading. A run reads the job pages that are new to us or last read over SOFTGARDEN_REREAD_DAYS ago (new ones
// first, up to SOFTGARDEN_MAX_PAGES), at most one request a second across the platform (HOST_PACING_RULES), and marks the
// rest still listed and open as seen. A page marked noindex, or without a posting naming its employer, is left out. The
// pages' posting dates are the time of reading, so jobs carry none.

const COMPONENT = 'Softgarden';
const DEFAULT_SITEMAP_HOURS = 20;
const DEFAULT_REREAD_DAYS = 30;
const DEFAULT_MAX_PAGES = 10_000;
const DEFAULT_PAGE_DELAY_MS = 1_000;
const SITEMAP_CONCURRENCY = 2;
const PAGE_CONCURRENCY = 2;
const SAVE_EVERY = 500;
const SITEMAP_SAVE_EVERY = 100;
const EMIT_EVERY = 200;
const TOUCH_BATCH = 5_000;
const PROGRESS_EVERY = 500;
// A body that stalls in the busy server is given up on.
const PAGE_HARD_LIMIT_MS = 90_000;
const SITEMAP_BODY_LIMIT_MS = 60_000;
// A site that answered 403 or 429 is left alone this long.
const REFUSED_SKIP_DAYS = 7;
const HOUR_MS = 60 * 60 * 1000;
const DAY_MS = 24 * HOUR_MS;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_STATE_FILE = path.resolve(moduleDir, '../../../cache/softgarden-postings.json');

interface PageState {
  /** When the page was last read (ms). */
  readAt: number;
  open: boolean;
}

export interface SoftgardenState {
  /** Site host -> when its sitemap was last read, or tried (ms). */
  sitemapReadAt: Record<string, number>;
  /** Site host -> the job pages its sitemap listed when last read. */
  sitemaps: Record<string, string[]>;
  /** Job page URL -> what its last read found. */
  pages: Record<string, PageState>;
  /** Site host -> when it last answered with 403 or 429: skipped for a while. */
  refused: Record<string, number>;
}

/** The sites to read: `customer` (or `customer.softgarden.io`) lines, each once, as hosts. */
export function softgardenHosts(lines: string[]): string[] {
  const hosts = new Set<string>();
  for (const line of lines) {
    const customer = line.split('|')[0].trim().toLowerCase().replace(/^https?:\/\//, '').replace(/\/.*$/, '').replace(/\.softgarden\.io$/, '');
    if (/^[a-z0-9][a-z0-9-]*$/.test(customer)) hosts.add(`${customer}.softgarden.io`);
  }
  return [...hosts];
}

/** The job pages (https://{host}/job/{id}/...) a site's sitemap lists on that site, each job once by id. */
export function readSoftgardenSitemap(xml: string, host: string): string[] {
  const jobs = new Map<string, string>();
  for (const [, loc] of xml.matchAll(/<url>\s*<loc>\s*([^<\s]+)\s*<\/loc>/gi)) {
    let url: URL;
    try {
      url = new URL(loc.replace(/&amp;/g, '&'));
    } catch {
      continue;
    }
    const id = url.pathname.match(/^\/job\/(\d+)(?:\/|$)/)?.[1];
    if (url.protocol !== 'https:' || url.host.toLowerCase() !== host || !id) continue;
    if (!jobs.has(id)) jobs.set(id, `https://${host}${url.pathname}`);
  }
  return [...jobs.values()];
}

/** A job from a job page; null for a page without a posting naming its employer, a closed one, or one marked noindex. */
export function readSoftgardenJobPage(url: string, html: string, xRobotsTag: string | null, nowMs = Date.now()): NormalizedPortalJob | null {
  if (readPageDirectives(xRobotsTag, html, nowMs).noindex) return null;
  const posting = readJobPostingNode(html);
  const organization = posting?.hiringOrganization as { name?: unknown } | undefined;
  const name = String(organization?.name ?? '').replace(/\s+/g, ' ').trim();
  if (!posting || !name) return null;
  const site: EmployerSite = { indexUrl: `${new URL(url).origin}/`, pathPrefix: '/job/', name };
  // Softgarden writes the time of reading as datePosted, and two years on as validThrough (2026-10-10: a job page with id
  // 43560189, years old, said posted that minute), so neither says anything; the sitemap's lastmod is that day too.
  const job = mapEmployerSitePosting(site, url, { ...posting, datePosted: undefined, validThrough: undefined }, nowMs);
  return job ? { ...job, tags: ['Employer site', 'Softgarden'] } : null;
}

function stateFile(): string {
  return process.env.SOFTGARDEN_STATE_FILE || DEFAULT_STATE_FILE;
}

async function loadState(): Promise<SoftgardenState> {
  try {
    const parsed = JSON.parse(await readFile(stateFile(), 'utf8')) as Partial<SoftgardenState>;
    return { sitemapReadAt: parsed.sitemapReadAt ?? {}, sitemaps: parsed.sitemaps ?? {}, pages: parsed.pages ?? {}, refused: parsed.refused ?? {} };
  } catch {
    return { sitemapReadAt: {}, sitemaps: {}, pages: {}, refused: {} };
  }
}

async function saveState(state: SoftgardenState): Promise<void> {
  const file = stateFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(state), 'utf8');
  await rename(`${file}.tmp`, file);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, Math.max(0, ms)));
}

async function fetchText(url: string, accept: string, limitMs: number): Promise<{ status: number; text: string; xRobotsTag: string | null }> {
  const response = await scraperFetch(url, { method: 'GET', signal: AbortSignal.timeout(limitMs), headers: { Accept: accept } }, { noStore: true });
  if (!response.ok) {
    await response.body?.cancel().catch(() => undefined);
    return { status: response.status, text: '', xRobotsTag: null };
  }
  const text = new TextDecoder().decode(await readBodyWithin(response, limitMs));
  return { status: response.status, text, xRobotsTag: response.headers.get('x-robots-tag') };
}

/**
 * Reads the sitemaps that are due (never read first, then the oldest), saving as it goes. A site that's gone (404: "Unknown
 * subdomain") or that robots.txt closes lists nothing; one that can't be read keeps what it listed before until its next
 * turn. A 403 or 429 stops the reading (the platform asked us to wait), and the next run carries on.
 */
async function refreshSitemaps(state: SoftgardenState, hosts: string[], nowMs: number, sitemapMs: number): Promise<{ due: number; read: number; failed: number; stopped: boolean }> {
  const due = hosts
    .filter((host) => !state.refused[host] && nowMs - (state.sitemapReadAt[host] ?? 0) >= sitemapMs)
    .sort((a, b) => (state.sitemapReadAt[a] ?? 0) - (state.sitemapReadAt[b] ?? 0));
  let read = 0;
  let failed = 0;
  let sinceSave = 0;
  let stopped = false;
  const queue = [...due];
  await Promise.all(Array.from({ length: SITEMAP_CONCURRENCY }, async () => {
    for (let host = queue.shift(); host; host = queue.shift()) {
      if (isScrapeDeadlineReached() || stopped) break;
      try {
        const page = await fetchText(`https://${host}/sitemap.xml`, 'application/xml,text/xml,*/*', SITEMAP_BODY_LIMIT_MS);
        if (page.status === 200) state.sitemaps[host] = readSoftgardenSitemap(page.text, host);
        else if (page.status === 404 || page.status === 410) state.sitemaps[host] = [];
        else throw new HttpStatusError(page.status, `https://${host}/sitemap.xml`, 'sitemap');
        state.sitemapReadAt[host] = nowMs;
        read += 1;
      } catch (error) {
        if (isRobotsDisallowedError(error)) {
          state.sitemaps[host] = [];
          state.sitemapReadAt[host] = nowMs;
          read += 1;
          continue;
        }
        failed += 1;
        if (isRateLimitedScrapeError(error)) {
          stopped = true;
          state.refused[host] = nowMs;
        } else {
          // Tried: it waits its turn like the rest, keeping what it listed before.
          state.sitemapReadAt[host] = nowMs;
          state.sitemaps[host] ??= [];
        }
        if (failed <= 3) scrapeLog.warn(`[Softgarden] ${host}: ${String(error)}`);
      }
      sinceSave += 1;
      if (sinceSave >= SITEMAP_SAVE_EVERY) {
        sinceSave = 0;
        await saveState(state);
      }
    }
  }));
  return { due: due.length, read, failed, stopped };
}

export interface SoftgardenRunOptions {
  nowMs?: number;
  hosts?: string[];
  maxPages?: number;
  rereadDays?: number;
  sitemapHours?: number;
  pageDelayMs?: number;
}

export async function fetchAllSoftgardenJobs(options: SoftgardenRunOptions = {}): Promise<ScrapedJob[]> {
  const nowMs = options.nowMs ?? Date.now();
  const componentName = getScrapeHttpCacheSettings()?.componentName ?? COMPONENT;
  const only = (process.env.SOFTGARDEN_SITES ?? '').split(',').map((value) => value.trim()).filter(Boolean);
  const hosts = options.hosts ?? softgardenHosts(only.length > 0 ? only : readPlatformDiscoveryLines('softgarden'));
  const maxPages = options.maxPages ?? Number(process.env.SOFTGARDEN_MAX_PAGES || DEFAULT_MAX_PAGES);
  const rereadMs = (options.rereadDays ?? Number(process.env.SOFTGARDEN_REREAD_DAYS || DEFAULT_REREAD_DAYS)) * DAY_MS;
  const sitemapMs = (options.sitemapHours ?? Number(process.env.SOFTGARDEN_SITEMAP_HOURS || DEFAULT_SITEMAP_HOURS)) * HOUR_MS;
  const pageDelayMs = options.pageDelayMs ?? Number(process.env.SOFTGARDEN_PAGE_DELAY_MS ?? DEFAULT_PAGE_DELAY_MS);
  const state = await loadState();
  for (const [host, at] of Object.entries(state.refused)) if (nowMs - at >= REFUSED_SKIP_DAYS * DAY_MS) delete state.refused[host];
  // Sites taken off the list are forgotten, and their pages with them.
  const onList = new Set(hosts);
  for (const host of Object.keys(state.sitemaps)) if (!onList.has(host)) delete state.sitemaps[host];
  for (const host of Object.keys(state.sitemapReadAt)) if (!onList.has(host)) delete state.sitemapReadAt[host];

  const refreshed = await refreshSitemaps(state, hosts, nowMs, sitemapMs);
  if (refreshed.due > 0) {
    scrapeLog.info(`[Softgarden] ${refreshed.read} of ${refreshed.due} due site sitemap(s) read (${hosts.length} sites), ${refreshed.failed} unreadable${refreshed.stopped ? '; stopped: the platform asked us to wait' : ''}.`);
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
  const toRead = [...unread, ...stale].filter((url) => !state.refused[new URL(url).host]);
  scrapeLog.info(`[Softgarden] ${listed.size} job page(s) listed, ${fresh.length} still open, reading up to ${Math.min(maxPages, toRead.length)} of ${toRead.length}.`);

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
        const page = await fetchText(url, 'text/html,application/xhtml+xml', PAGE_HARD_LIMIT_MS - 30_000);
        // Keyed by the listed address, which marks it seen on later runs, wherever the page redirected.
        const job = page.status === 200 ? readSoftgardenJobPage(url, page.text, page.xRobotsTag, nowMs) : null;
        state.pages[url] = { readAt: nowMs, open: Boolean(job) };
        if (job) {
          pending.push(job);
          opened += 1;
        }
      } catch (error) {
        failed += 1;
        if (failed <= 5) scrapeLog.warn(`[Softgarden] ${String(error)}`);
        // A 403 or 429 cools down the whole platform's domain, so the run stops, the rest wait for the next one, and that site
        // is skipped for REFUSED_SKIP_DAYS; robots.txt refusing a page refuses that site's pages this run.
        if (isRateLimitedScrapeError(error)) {
          cooledDown = true;
          state.refused[host] = nowMs;
        } else if (isRobotsDisallowedError(error)) refusedHosts.add(host);
      }
      read += 1;
      readSinceSave += 1;
      if (read % PROGRESS_EVERY === 0) scrapeLog.info(`[Softgarden] read ${read} (${opened} open, ${failed} failed).`);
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
  scrapeLog.info(`[Softgarden] read ${read} (${opened} open, ${failed} failed), ${left} left for later${refusedHosts.size ? `; ${refusedHosts.size} site(s) refused us` : ''}${cooledDown ? '; stopped: the platform asked us to wait' : ''}.`);
  if (left > 0 || isScrapeDeadlineReached()) reportScrapeIncomplete(`${left} job page(s) left for the next run`);
  return found;
}
