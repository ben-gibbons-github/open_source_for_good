import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { gunzipSync } from 'node:zlib';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { HttpStatusError, normalizeJobsWithCoordinates, postedSalary, type NormalizedPortalJob } from '../core/PortalIngestionUtils.js';
import { schemaOrgMeta, schemaOrgSalary } from '../core/SchemaOrgJobPosting.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { emitPartialScrapedJobs, getScrapeHttpCacheSettings, isScrapeDeadlineReached, reportScrapeIncomplete } from '../core/ScrapeRunContext.js';
import { readBodyWithin, scraperFetch } from '../core/httpCache/ScraperHttpCache.js';
import { isRobotsDisallowedError } from '../core/httpCache/ScraperHttpErrors.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { readComponentJobKeys, touchScrapedJobKeys } from '../db/ScrapedJobsDb.js';

// CareerPlug (app.careerplug.com): hiring for franchises and local businesses — restaurants, home
// services, insurance agencies, fitness, cleaning. Its sitemap (listed in robots.txt) names every job
// page with the date its entry last changed; a job page carries a schema.org JobPosting, and a closed
// job redirects to the account page. Pages are ~140 KB, so they skip the HTTP cache: each run reads only
// postings that are new or whose sitemap entry changed (up to CAREERPLUG_MAX_PAGES_PER_RUN, so a first
// run spreads over several days), remembers each posting's entry date and whether it was open in
// cache/careerplug-postings.json, and marks unchanged open postings as seen without reading them again.
const SITEMAP_INDEX_URL = 'https://s3.amazonaws.com/careerplug-sitemaps/careerplug_com/sitemap.xml.gz';
// CareerPlug's white-label portals (every account's robots.txt names their sitemaps too): their postings answer at
// app.careerplug.com/jobs/{id} like CareerPlug's own (2026-10-10: ~32k postings changed in 90 days that careerplug_com
// doesn't list: APS 16.3k, R365 Hire 13k, OT Recruit 3.1k).
const PARTNER_SITEMAP_INDEX_URLS = ['apscareerportal_com', 'careinhomesjobs_com', 'r365hire_com', 'otrecruit_com']
  .map((name) => `https://s3.amazonaws.com/careerplug-sitemaps/${name}/sitemap.xml.gz`);
const PORTAL_DOMAINS = '(?:careerplug|apscareerportal|careinhomesjobs|r365hire|otrecruit)\\.com';
// An account's job list ({account}.careerplug.com/jobs) carries every open posting of the account as JobPosting items,
// 30 a page, with the same fields as the posting's own page: one request for up to 30 postings, where each posting's page
// costs one (2026-10-10: ~432k postings changed in 90 days, ~1,200 pages an hour on the busy server).
const ACCOUNT_PAGE_SIZE = 30;
const MAX_ACCOUNT_PAGES = 40;
const ACCOUNT_REREAD_MS = 20 * 60 * 60 * 1000;
const JOB_URL = 'https://app.careerplug.com/jobs/';
const COMPONENT = 'CareerPlug';
const DEFAULT_MAX_AGE_DAYS = 90;
const DEFAULT_MAX_PAGES_PER_RUN = 40_000;
// careerplug.com's pacing (HOST_PACING_RULES, 1.5 s across its hosts) sets the request rate; more workers only overlap the
// busy server's slow requests (2026-10-10: ~25 s each, end to end, so 4 workers made 0.16 requests a second of the 0.67 allowed).
const CONCURRENCY = 8;
const REQUEST_DELAY_MS = 200;
const DEFAULT_PART_RETRY_DELAY_MS = 10_000;
// Often enough that a restart costs a few minutes of reading (2026-10-10: ~1,200 pages an hour on the busy server).
const SAVE_EVERY = 500;
// Bodies are read under deadlines of their own: a noStore response's body isn't, and a page whose body stalled held its
// worker for good (2026-10-10: all four stuck from 11:27 UTC in a 600-minute run, so nothing more was saved or read).
const PAGE_BODY_LIMIT_MS = 60_000;
const SITEMAP_BODY_LIMIT_MS = 180_000;
const EMIT_EVERY = 500;
const TOUCH_BATCH = 5_000;
const DAY_MS = 24 * 60 * 60 * 1000;

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const DEFAULT_STATE_FILE = path.resolve(moduleDir, '../../../cache/careerplug-postings.json');

interface PostingState {
  /** The sitemap entry's lastmod when the page was read. */
  lastmod: string;
  open: boolean;
}

interface CareerPlugState {
  postings: Record<string, PostingState>;
  /** Account host ({account}.careerplug.com) -> when its job list was last read in full (ms). */
  accounts?: Record<string, number>;
}

interface JobPosting {
  '@type'?: string;
  title?: string;
  description?: string;
  datePosted?: string;
  validThrough?: string;
  employmentType?: string | string[];
  jobLocationType?: string;
  hiringOrganization?: { name?: string };
  jobLocation?: { address?: PostalAddress } | Array<{ address?: PostalAddress }>;
  baseSalary?: unknown;
  industry?: string;
}

interface PostalAddress {
  addressLocality?: string;
  addressRegion?: string;
  addressCountry?: string;
}

export interface SitemapJob {
  id: string;
  lastmod: string;
}

function stateFile(): string {
  return process.env.CAREERPLUG_STATE_FILE || DEFAULT_STATE_FILE;
}

async function loadState(): Promise<CareerPlugState> {
  try {
    const parsed = JSON.parse(await readFile(stateFile(), 'utf8')) as Partial<CareerPlugState>;
    return { postings: parsed.postings ?? {} };
  } catch {
    return { postings: {} };
  }
}

async function saveState(state: CareerPlugState): Promise<void> {
  const file = stateFile();
  await mkdir(path.dirname(file), { recursive: true });
  await writeFile(`${file}.tmp`, JSON.stringify(state), 'utf8');
  await rename(`${file}.tmp`, file);
}

export function parseSitemapLocs(xml: string): string[] {
  return Array.from(xml.matchAll(/<loc>([^<]+)<\/loc>/g), (match) => match[1].trim());
}

/** Job pages and their entry dates from a sitemap part. */
export function parseCareerPlugJobs(xml: string): SitemapJob[] {
  const pattern = new RegExp(`<loc>https://app\\.${PORTAL_DOMAINS}/jobs/(\\d+)</loc>\\s*<lastmod>([^<]+)</lastmod>`, 'g');
  return Array.from(xml.matchAll(pattern), (match) => ({ id: match[1], lastmod: match[2] }));
}

/** The account a job page belongs to ({account}.careerplug.com, or a partner portal's), from its share links; null if none. */
export function careerPlugAccountOf(html: string): string | null {
  const match = html.match(new RegExp(`https?(?:://|%3A%2F%2F)((?!app\\.|www\\.)[a-z0-9-]+\\.${PORTAL_DOMAINS})(?:/|%2F)j(?:/|%2F)`, 'i'));
  return match ? match[1].toLowerCase() : null;
}

/** The postings an account's job list page carries (its JSON-LD ItemList of JobPostings), each with its CareerPlug job id. */
export function parseCareerPlugAccountPage(html: string): Array<{ id: string; posting: JobPosting }> {
  for (const match of html.matchAll(/<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)) {
    try {
      const data = JSON.parse(match[1]) as { '@type'?: string; itemListElement?: Array<{ item?: JobPosting & { identifier?: { value?: unknown } } }> };
      if (data?.['@type'] !== 'ItemList') continue;
      return (data.itemListElement ?? []).flatMap(({ item }) => {
        const id = String(item?.identifier?.value ?? '').trim();
        if (!item || item['@type'] !== 'JobPosting' || !/^\d+$/.test(id)) return [];
        // The list gives the description as plain text, one paragraph a line.
        const text = String(item.description ?? '');
        const description = /<[a-z][^>]*>/i.test(text) ? text : text.split(/\n+/).map((line) => line.trim()).filter(Boolean).map((line) => `<p>${line}</p>`).join('');
        return [{ id, posting: { ...item, description } }];
      });
    } catch {
      // Not JSON: skip it.
    }
  }
  return [];
}

/** The JobPosting in a job page's JSON-LD; null when the page has none (a closed job's redirect). */
export function extractCareerPlugPosting(html: string): JobPosting | null {
  for (const match of html.matchAll(/<script[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)) {
    try {
      const data = JSON.parse(match[1]) as JobPosting | JobPosting[];
      const posting = (Array.isArray(data) ? data : [data]).find((node) => node?.['@type'] === 'JobPosting');
      if (posting) return posting;
    } catch {
      // Not JSON: skip it.
    }
  }
  return null;
}

function decodeEntities(value: string): string {
  return value.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
}

function formatEmploymentType(value: string | string[] | undefined): string {
  const raw = String((Array.isArray(value) ? value[0] : value) ?? '').toLowerCase();
  if (/part/.test(raw)) return 'Part-time';
  if (/contract|contractor/.test(raw)) return 'Contract';
  if (/temp|seasonal/.test(raw)) return 'Temporary';
  if (/intern/.test(raw)) return 'Internship';
  return 'Full-time';
}

export function mapCareerPlugPosting(id: string, posting: JobPosting, nowMs = Date.now()): NormalizedPortalJob | null {
  const title = String(posting.title ?? '').trim();
  if (!title) return null;
  const validThroughMs = Date.parse(String(posting.validThrough ?? ''));
  if (Number.isFinite(validThroughMs) && validThroughMs < nowMs - DAY_MS) return null;
  const places = (Array.isArray(posting.jobLocation) ? posting.jobLocation : posting.jobLocation ? [posting.jobLocation] : [])
    .map(({ address }) => [address?.addressLocality, address?.addressRegion, address?.addressCountry].map((part) => String(part ?? '').trim()).filter(Boolean).join(', '))
    .filter(Boolean);
  const isRemote = /telecommute/i.test(String(posting.jobLocationType ?? ''));
  const postedMs = Date.parse(String(posting.datePosted ?? ''));
  return {
    title,
    company: String(posting.hiringOrganization?.name ?? '').trim() || 'Employer not named',
    location: Array.from(new Set(places)).slice(0, 3).join('; ') || (isRemote ? 'Remote' : 'Unknown'),
    remote: isRemote ? 'Remote' : 'Unknown',
    type: formatEmploymentType(posting.employmentType),
    sourceUrl: `${JOB_URL}${id}`,
    posted: Number.isFinite(postedMs) ? new Date(postedMs).toISOString() : undefined,
    // The description comes HTML-escaped inside the JSON.
    description: decodeEntities(String(posting.description ?? '')),
    tags: ['CareerPlug'],
    ...postedSalary(schemaOrgSalary(posting.baseSalary)),
    meta: schemaOrgMeta(posting as Record<string, unknown>),
  };
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function fetchGzipXml(url: string): Promise<string> {
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(180_000),
    headers: { Accept: 'application/xml,application/x-gzip,*/*' },
  // Gzip files: the HTTP cache keeps text, and the sitemap is read fresh each run anyway.
  }, { noStore: true });
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  const bytes = Buffer.from(await readBodyWithin(response, SITEMAP_BODY_LIMIT_MS));
  return (bytes[0] === 0x1f && bytes[1] === 0x8b ? gunzipSync(bytes) : bytes).toString('utf8');
}

/** A job page: its posting (null when the job has closed: the page redirects away) and the account it belongs to. */
async function fetchPosting(id: string): Promise<{ posting: JobPosting | null; account: string | null }> {
  const url = `${JOB_URL}${id}`;
  const response = await scraperFetch(url, {
    method: 'GET',
    signal: AbortSignal.timeout(60_000),
    headers: { Accept: 'text/html' },
  }, { noStore: true });
  if (response.status === 404 || response.status === 410) return { posting: null, account: null };
  if (!response.ok) throw new HttpStatusError(response.status, url, response.statusText);
  if (!/\/jobs\/\d+/.test(response.url || url)) return { posting: null, account: null };
  const html = new TextDecoder().decode(await readBodyWithin(response, PAGE_BODY_LIMIT_MS));
  return { posting: extractCareerPlugPosting(html), account: careerPlugAccountOf(html) };
}

/** Every posting an account's job list carries, page by page; null when its first page can't be read. */
async function fetchAccountPostings(host: string): Promise<Array<{ id: string; posting: JobPosting }> | null> {
  const all = new Map<string, JobPosting>();
  for (let page = 1; page <= MAX_ACCOUNT_PAGES; page += 1) {
    const url = `https://${host}/jobs${page > 1 ? `?page=${page}` : ''}`;
    const response = await scraperFetch(url, {
      method: 'GET',
      signal: AbortSignal.timeout(60_000),
      headers: { Accept: 'text/html' },
    }, { noStore: true });
    if (!response.ok) {
      await response.body?.cancel().catch(() => undefined);
      if (page === 1) return null;
      break;
    }
    const items = parseCareerPlugAccountPage(new TextDecoder().decode(await readBodyWithin(response, PAGE_BODY_LIMIT_MS)));
    const before = all.size;
    for (const item of items) all.set(item.id, item.posting);
    if (items.length < ACCOUNT_PAGE_SIZE || all.size === before) break;
    await sleep(REQUEST_DELAY_MS);
  }
  return Array.from(all, ([id, posting]) => ({ id, posting }));
}

function maxAgeDays(): number {
  const days = Number(process.env.CAREERPLUG_MAX_AGE_DAYS);
  return Number.isFinite(days) && days > 0 ? days : DEFAULT_MAX_AGE_DAYS;
}

export async function fetchAllCareerPlugJobs(): Promise<ScrapedJob[]> {
  const nowMs = Date.now();
  const componentName = getScrapeHttpCacheSettings()?.componentName ?? COMPONENT;
  const maxPages = Number(process.env.CAREERPLUG_MAX_PAGES_PER_RUN || DEFAULT_MAX_PAGES_PER_RUN);
  const cutoff = new Date(nowMs - maxAgeDays() * DAY_MS).toISOString();

  // Every job entry changed inside the window, newest parts (newest ids) first.
  // The index gets a second try too (2026-10-06: one timeout fetching it had ended a run).
  const indexUrl = process.env.CAREERPLUG_SITEMAP_URL || SITEMAP_INDEX_URL;
  const indexXml = await fetchGzipXml(indexUrl).catch(async (error) => {
    scrapeLog.warn(`[CareerPlug] Sitemap index failed once (${String(error)}); trying again.`);
    await sleep(Number(process.env.CAREERPLUG_PART_RETRY_MS ?? DEFAULT_PART_RETRY_DELAY_MS));
    return fetchGzipXml(indexUrl);
  });
  const parts = parseSitemapLocs(indexXml).reverse();
  // The partner portals' indexes too (a single part each, or a few); one that can't be read waits for the next run.
  if (!process.env.CAREERPLUG_SITEMAP_URL) {
    for (const partnerIndex of PARTNER_SITEMAP_INDEX_URLS) {
      try {
        const xml = await fetchGzipXml(partnerIndex);
        const partnerParts = parseSitemapLocs(xml);
        // An index lists its parts; a lone sitemap lists jobs, and is a part itself.
        parts.push(...(/<sitemapindex/i.test(xml) ? partnerParts : [partnerIndex]));
      } catch (error) {
        scrapeLog.warn(`[CareerPlug] Partner sitemap skipped this run: ${partnerIndex} (${String(error)})`);
      }
    }
  }
  const entries = new Map<string, string>();
  // A part that fails twice is skipped, not the run (2026-10-06: one "fetch failed" on sitemap25 during a network outage
  // had ended the run with 0 jobs); its jobs wait for the next run.
  let partsFailed = 0;
  let lastError: unknown;
  for (const part of parts) {
    let xml: string | null = null;
    for (let attempt = 1; attempt <= 2 && xml === null; attempt += 1) {
      try {
        xml = await fetchGzipXml(part);
      } catch (error) {
        lastError = error;
        if (attempt < 2) await sleep(Number(process.env.CAREERPLUG_PART_RETRY_MS ?? DEFAULT_PART_RETRY_DELAY_MS));
      }
    }
    if (xml === null) {
      partsFailed += 1;
      scrapeLog.warn(`[CareerPlug] Sitemap part skipped this run: ${part} (${String(lastError)})`);
      continue;
    }
    for (const job of parseCareerPlugJobs(xml)) if (job.lastmod >= cutoff) entries.set(job.id, job.lastmod);
  }
  if (parts.length > 0 && partsFailed === parts.length) throw lastError;
  if (partsFailed > 0) reportScrapeIncomplete(`${partsFailed} of ${parts.length} sitemap part(s) couldn't be read`);

  const state = await loadState();
  // A sitemap with nothing inside the window is stale or broken, not every job closed (2026-10-04: its newest entry was
  // 2026-06-29 while it still listed 85k job pages): keep what we know, and say so.
  if (entries.size === 0) {
    reportScrapeIncomplete(`the sitemap lists no job changed in the last ${maxAgeDays()} days`);
    scrapeLog.warn(`[CareerPlug] The sitemap lists no job changed in the last ${maxAgeDays()} days; ${Object.keys(state.postings).length} known posting(s) kept.`);
    return [];
  }
  const toRead: SitemapJob[] = [];
  const unchangedOpen: string[] = [];
  for (const [id, lastmod] of entries) {
    const known = state.postings[id];
    if (!known) toRead.push({ id, lastmod });
    else if (known.lastmod !== lastmod) toRead.push({ id, lastmod });
    else if (known.open) unchangedOpen.push(id);
  }
  // New postings before changed ones; newest ids first.
  toRead.sort((a, b) => Number(Boolean(state.postings[a.id])) - Number(Boolean(state.postings[b.id])) || Number(b.id) - Number(a.id));

  // Unchanged open postings: still listed, so still open.
  let touched = 0;
  for (let start = 0; start < unchangedOpen.length; start += TOUCH_BATCH) {
    const keys = unchangedOpen.slice(start, start + TOUCH_BATCH).map((id) => buildScrapedJobKey({ source: COMPONENT, source_url: `${JOB_URL}${id}` } as ScrapedJob));
    touched += touchScrapedJobKeys(componentName, keys);
  }

  const queue = toRead.slice(0, maxPages);
  const found: ScrapedJob[] = [];
  let pending: NormalizedPortalJob[] = [];
  let read = 0;
  let closed = 0;
  let failed = 0;
  let stopped = false;
  let refused = '';
  const flush = async () => {
    if (pending.length === 0) return;
    const batch = await normalizeJobsWithCoordinates(COMPONENT, pending);
    pending = [];
    found.push(...batch);
    await emitPartialScrapedJobs(batch);
  };
  // A posting page names its account; the account's job list then gives its other postings, up to 30 a request, and those
  // leave the queue. Only postings the list carries are opened; nothing is closed for a list that can't be read.
  const handled = new Set<string>();
  const accountsRead = state.accounts ?? (state.accounts = {});
  // Postings already stored (from earlier runs, or before the state file knew them): a list showing one open marks it seen
  // instead of saving it again (2026-10-10: after a restart a whole batch of 496 was re-saved unchanged, which the busy
  // server pays for).
  const storedKeys = new Set(readComponentJobKeys(componentName));
  const keyOf = (id: string) => buildScrapedJobKey({ source: COMPONENT, source_url: `${JOB_URL}${id}` } as ScrapedJob);
  let changesSinceSave = 0;
  const expanding = new Set<string>();
  let accounts = 0;
  let fromAccounts = 0;
  let accountsFailed = 0;
  const expandAccount = async (host: string) => {
    if (expanding.has(host) || nowMs - (accountsRead[host] ?? 0) < ACCOUNT_REREAD_MS) return;
    expanding.add(host);
    let items: Array<{ id: string; posting: JobPosting }> | null;
    try {
      items = await fetchAccountPostings(host);
    } catch (error) {
      items = null;
      if (accountsFailed < 3) scrapeLog.warn(`[CareerPlug] account ${host}: ${String(error)}`);
    }
    if (!items) {
      accountsFailed += 1;
      return;
    }
    accountsRead[host] = nowMs;
    accounts += 1;
    const seenStored: string[] = [];
    for (const { id, posting } of items) {
      const lastmod = entries.get(id);
      if (!lastmod || handled.has(id)) continue;
      handled.add(id);
      changesSinceSave += 1;
      const known = state.postings[id];
      if (known && known.lastmod === lastmod && known.open) continue;
      if (!known && storedKeys.has(keyOf(id))) {
        state.postings[id] = { lastmod, open: true };
        seenStored.push(keyOf(id));
        continue;
      }
      const job = mapCareerPlugPosting(id, posting, nowMs);
      state.postings[id] = { lastmod, open: Boolean(job) };
      if (job) {
        pending.push(job);
        fromAccounts += 1;
      }
    }
    if (seenStored.length > 0) touched += touchScrapedJobKeys(componentName, seenStored);
  };
  const worker = async () => {
    for (let next = queue.shift(); next; next = queue.shift()) {
      if (isScrapeDeadlineReached()) {
        stopped = true;
        return;
      }
      if (handled.has(next.id)) continue;
      try {
        const { posting, account } = await fetchPosting(next.id);
        const job = posting ? mapCareerPlugPosting(next.id, posting, nowMs) : null;
        state.postings[next.id] = { lastmod: next.lastmod, open: Boolean(job) };
        handled.add(next.id);
        if (job) pending.push(job);
        else closed += 1;
        if (job && account) await expandAccount(account);
      } catch (error) {
        // robots.txt refusing a posting page refuses them all (one host), and one it couldn't read counts as a refusal for
        // ten minutes: the run ends and the rest waits for the next one (2026-10-06: an unreachable robots.txt refused all 40,000
        // postings of a run, one by one, over 55 minutes).
        if (isRobotsDisallowedError(error)) {
          if (!refused) scrapeLog.warn(`[CareerPlug] ${String(error)}; stopping this run (the next one picks up where it left off).`);
          refused = error.rule === 'robots.txt unreachable' ? 'robots.txt unreachable' : 'robots.txt disallows';
          queue.length = 0;
          return;
        }
        failed += 1;
        if (failed <= 5) scrapeLog.warn(`[CareerPlug] ${next.id}: ${String(error)}`);
      }
      read += 1;
      changesSinceSave += 1;
      if (pending.length >= EMIT_EVERY) await flush();
      // By changes, not pages: an account list can settle hundreds of postings for one page read.
      if (changesSinceSave >= SAVE_EVERY) {
        changesSinceSave = 0;
        await saveState(state);
      }
      await sleep(REQUEST_DELAY_MS);
    }
  };
  await Promise.all(Array.from({ length: CONCURRENCY }, worker));
  await flush();

  // Forget postings whose entries left the window.
  for (const id of Object.keys(state.postings)) if (!entries.has(id)) delete state.postings[id];
  await saveState(state);

  const left = toRead.filter((job) => !handled.has(job.id)).length;
  if (stopped || refused || left > 0) reportScrapeIncomplete(refused || (stopped ? 'deadline' : `${left} posting(s) left for the next run`));
  scrapeLog.info(`[CareerPlug] ${entries.size} listed posting(s): read ${read} (${closed} closed, ${failed} failed), ${fromAccounts} more from ${accounts} account list(s) (${accountsFailed} unreadable), ${touched} unchanged open posting(s) kept, ${left} left for later.`);
  return found;
}
