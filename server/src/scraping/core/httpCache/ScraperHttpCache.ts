import {
  getCurrentScraperSource,
  recordUrlCacheHit,
  recordUrlCacheMiss,
} from '../ScrapeDebugTelemetry.js';
import { shouldTreat403AsRateLimit } from '../ScrapeRunContext.js';
import { RateLimitedScrapeError, RobotsDisallowedError, isRateLimitedScrapeError, isRateLimitedStatus } from './ScraperHttpErrors.js';
import { checkRobots, crawlDelayMsFor, politenessChecksEnabled } from './RobotsPolicy.js';
import { looksLikeBrowserUserAgent, SCRAPER_USER_AGENT } from './ScraperIdentity.js';
import { HOST_PACING_RULES } from '../SourceCompliance.js';
import { listScraperHttpCacheSources } from '../../../database/CacheDatabase.js';
import {
  describeGlobalScraperHttpCachePolicy,
  isCachedPageFresh,
  resolveDefaultScraperHttpCachePolicy,
  resolveScraperHttpCachePolicy,
  resolveScraperHttpCachePolicyForSource,
  type ScraperHttpCacheMode,
  type ScraperHttpCachePolicy,
} from './ScraperHttpCachePolicy.js';
import {
  buildCacheKey,
  deleteCachedPagesOlderThan,
  getHttpCacheDatabaseEntryCount,
  peekHttpCacheDatabaseEntryCount,
  isReplayableCacheEntry,
  loadCacheEntry,
  makeResponseFromCacheEntry,
  normalizeMethod,
  resolveUrl,
  saveCacheEntry,
  shouldCacheUrl,
  toHeaderRecord,
  type CachedHttpResponse,
} from './ScraperHttpCacheStorage.js';

export { RateLimitedScrapeError, isRateLimitedScrapeError, RobotsDisallowedError, isRobotsDisallowedError } from './ScraperHttpErrors.js';

/**
 * Every scraper request goes through scraperFetch(). It is the one place that
 * decides whether a page is served from the SQLite cache or fetched again (see
 * ScraperHttpCachePolicy), enforces host rate-limit cooldowns, and logs the
 * request. Scrapers must not call fetch() (or other HTTP clients) directly;
 * ScraperNetworkAccess.test.ts enforces that. It also decides who we say we are
 * (always our crawler's User-Agent, never a browser's) and spaces requests to each
 * site by its robots.txt Crawl-delay and any rate its terms set (HOST_PACING_RULES).
 */

const DEFAULT_RATE_LIMIT_COOLDOWN_MS = 10 * 60 * 1000;
const SKIP_CACHED_HTTP_PAGES_ENV = 'SKIP_PARSING_CACHED_HTTP_PAGES';
const rateLimitedHosts = new Map<string, { untilMs: number; status: number }>();
const cachedResponses = new WeakSet<Response>();

/** Thrown in offline mode when a page isn't in the cache. */
export class ScraperHttpCacheOfflineMissError extends Error {
  constructor(readonly url: string) {
    super(`[ScraperHttpCache] offline mode: ${url} is not cached`);
    this.name = 'ScraperHttpCacheOfflineMissError';
  }
}

function getRateLimitCooldownMs(): number {
  return Math.max(1000, Number(process.env.SCRAPER_RATE_LIMIT_COOLDOWN_MS || DEFAULT_RATE_LIMIT_COOLDOWN_MS));
}

function isEnabled(value: string | undefined, defaultValue: boolean): boolean {
  if (value === undefined) {
    return defaultValue;
  }
  return !['0', 'false', 'no', 'off'].includes(value.trim().toLowerCase());
}

function getHost(url: string): string {
  try {
    return new URL(url).host.toLowerCase();
  } catch {
    return url;
  }
}

// URL parameters that carry credentials, on any host (Adzuna's app_key, many APIs' api_key, key or token): masked in
// logs, since a logged key is a leaked key (an Adzuna key once reached the repository through a saved log).
const SECRET_PARAM = /^(?:app_?key|api_?key|apikey|key|access_?token|token|auth|client_?secret|secret|signature|sig|password|pass)$/i;

/** The URL as logs may show it: credentials in its query, and Jooble's key in its path, masked. */
export function getSafeLogUrl(url: string): string {
  try {
    const parsed = new URL(url);
    if (parsed.hostname === 'jooble.org' && /^\/api\/[^/]+$/i.test(parsed.pathname)) {
      parsed.pathname = '/api/[REDACTED]';
    }
    for (const name of [...parsed.searchParams.keys()]) {
      if (SECRET_PARAM.test(name)) parsed.searchParams.set(name, '[REDACTED]');
    }
    if (parsed.password) parsed.password = '[REDACTED]';
    return parsed.toString();
  } catch {
    return url;
  }
}

// ── Logging ─────────────────────────────────────────────────────────────────
// One line per request: [ScraperHttp] <source> <OUTCOME> <status> <detail> <url>
// LOG_SCRAPER_HTTP = all (default) | network (skip cache hits) | errors | none
// Sites whose robots.txt refusal was already logged this run.
const robotsLoggedOrigins = new Set<string>();

type HttpLogOutcome = 'HIT' | 'MISS' | 'STALE' | 'REFRESH' | 'OFFLINE-MISS' | 'RATE-LIMITED' | 'COOLDOWN' | 'ERROR' | 'UNCACHEABLE' | 'ROBOTS';
const ERROR_OUTCOMES = new Set<HttpLogOutcome>(['OFFLINE-MISS', 'RATE-LIMITED', 'COOLDOWN', 'ERROR', 'ROBOTS']);

function getHttpLogLevel(): 'all' | 'network' | 'errors' | 'none' {
  const configured = String(process.env.LOG_SCRAPER_HTTP ?? '').trim().toLowerCase();
  if (configured === 'network' || configured === 'errors' || configured === 'none' || configured === 'all') {
    return configured;
  }
  // Older switch, kept working.
  return isEnabled(process.env.SKIP_HTTP_CACHE_HIT_LOGS, false) ? 'network' : 'all';
}

function formatBytes(bytes: number): string {
  return bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)}MB` : `${(bytes / 1024).toFixed(1)}KB`;
}

function logHttp(outcome: HttpLogOutcome, policy: ScraperHttpCachePolicy, method: string, url: string, detail: string): void {
  const level = getHttpLogLevel();
  const isError = ERROR_OUTCOMES.has(outcome) || /^[45]\d\d\b/.test(detail);
  if (level === 'none' || (level === 'errors' && !isError) || (level === 'network' && outcome === 'HIT')) {
    return;
  }
  const line = `[ScraperHttp] ${policy.source} ${outcome}${method === 'GET' ? '' : ` ${method}`} ${detail} ${getSafeLogUrl(url)}`;
  if (isError) {
    console.warn(line);
  } else {
    console.log(line);
  }
}

// ── Identity and request spacing ────────────────────────────────────────────

/** The request with our crawler's User-Agent in place of whatever the scraper set. */
function withOurIdentity(input: RequestInfo | URL, init: RequestInit | undefined, userAgent: string | undefined): RequestInit {
  const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
  headers.set('User-Agent', userAgent && !looksLikeBrowserUserAgent(userAgent) ? userAgent : SCRAPER_USER_AGENT);
  return { ...init, headers };
}

// A request never waits longer than this for its turn; past it the site counts as rate-limited.
const MAX_PACING_WAIT_MS = 10 * 60 * 1000;
// A request that waited for its turn gets this long to run, however long it had asked for.
const REQUEST_TIMEOUT_AFTER_WAIT_MS = 60_000;
const nextRequestAtByKey = new Map<string, number>();

function pacingFor(url: URL): { key: string; intervalMs: number } | null {
  const host = url.hostname.toLowerCase();
  const rule = HOST_PACING_RULES.find((entry) => host === entry.domain || host.endsWith(`.${entry.domain}`));
  const intervalMs = Math.max(crawlDelayMsFor(url), rule?.minIntervalMs ?? 0);
  if (intervalMs <= 0) return null;
  return { key: rule ? `domain:${rule.domain}` : url.origin, intervalMs };
}

function isTimeoutAbort(reason: unknown): boolean {
  return (reason as { name?: string } | undefined)?.name === 'TimeoutError';
}

/** Sleeps; a caller's own abort ends the wait, its timeout doesn't (the time spent queueing isn't the request's). */
function waitUnlessCancelled(ms: number, signal: AbortSignal | null | undefined): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted && !isTimeoutAbort(signal.reason)) {
      reject(signal.reason);
      return;
    }
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener('abort', () => {
      if (isTimeoutAbort(signal.reason)) return;
      clearTimeout(timer);
      reject(signal.reason);
    }, { once: true });
  });
}

/** A fresh timeout for a request that queued, still cancelled by the caller's own (non-timeout) abort. */
function timeoutAfterWait(signal: AbortSignal): AbortSignal {
  const controller = new AbortController();
  const timeout = AbortSignal.timeout(REQUEST_TIMEOUT_AFTER_WAIT_MS);
  timeout.addEventListener('abort', () => controller.abort(timeout.reason), { once: true });
  const followCaller = () => {
    if (!isTimeoutAbort(signal.reason)) controller.abort(signal.reason);
  };
  if (signal.aborted) followCaller();
  else signal.addEventListener('abort', followCaller, { once: true });
  return controller.signal;
}

/** Waits for this site's next request slot (robots.txt Crawl-delay, or a rate its terms set). */
async function waitForTurn(url: string, method: string, init: RequestInit): Promise<RequestInit> {
  if (!politenessChecksEnabled()) return init;
  const pacing = pacingFor(new URL(url));
  if (!pacing) return init;
  const now = Date.now();
  const slot = Math.max(now, nextRequestAtByKey.get(pacing.key) ?? 0);
  if (slot - now > MAX_PACING_WAIT_MS) throw new RateLimitedScrapeError(429, url, method);
  nextRequestAtByKey.set(pacing.key, slot + pacing.intervalMs);
  if (slot <= now) return init;
  await waitUnlessCancelled(slot - now, init.signal);
  return init.signal ? { ...init, signal: timeoutAfterWait(init.signal) } : init;
}

// ── Host rate limits ────────────────────────────────────────────────────────

function getRateLimitKey(url: string): string {
  const host = getHost(url);
  if (host === 'localhost' || host === '::1' || /^\d{1,3}(?:\.\d{1,3}){3}$/.test(host)) {
    return host;
  }

  const labels = host.split('.').filter(Boolean);
  return labels.length >= 2 ? labels.slice(-2).join('.') : host;
}

function getActiveHostRateLimit(url: string): { untilMs: number; status: number } | null {
  const rateLimit = rateLimitedHosts.get(getRateLimitKey(url));
  if (!rateLimit) {
    return null;
  }
  if (Date.now() >= rateLimit.untilMs) {
    rateLimitedHosts.delete(getRateLimitKey(url));
    return null;
  }
  return rateLimit;
}

/** Milliseconds until requests to this URL's host are allowed again (0 when not cooling down). */
export function getHostRateLimitRemainingMs(url: string): number {
  const rateLimit = getActiveHostRateLimit(url);
  return rateLimit ? Math.max(0, rateLimit.untilMs - Date.now()) : 0;
}

function markHostRateLimited(url: string, status: number): void {
  rateLimitedHosts.set(getRateLimitKey(url), {
    untilMs: Date.now() + getRateLimitCooldownMs(),
    status,
  });
}

function attachFromCacheFlag(response: Response, fromCache: boolean): Response & { fromCache: boolean } {
  Object.defineProperty(response, 'fromCache', {
    value: fromCache,
    enumerable: true,
    configurable: true,
    writable: false,
  });
  return response as Response & { fromCache: boolean };
}

function formatAge(ms: number): string {
  const hours = ms / 3_600_000;
  return hours >= 48 ? `${(hours / 24).toFixed(1)}d` : `${hours.toFixed(1)}h`;
}

export interface ScraperFetchOptions {
  /** Keys the cached page to a period (see cacheScopeForDays); the request itself is unchanged. */
  cacheScope?: string;
  /**
   * Neither replays nor stores the page (for large pages a scraper keeps its own parsed state of);
   * host cooldowns and offline mode still apply. The body is left unread, so the caller can stop
   * reading part-way.
   */
  noStore?: boolean;
  /** No log line per request (background checks that report their own totals). */
  quiet?: boolean;
  /**
   * Whether a page is worth keeping: pages it rejects (an API's intermittent 400 or empty 200) are
   * neither stored nor replayed, so the next request goes back to the site.
   */
  accept?: (status: number, bodyText: string) => boolean;
  /**
   * For APIs that ask for a specific User-Agent (USAJobs: the registered email address). Anything that
   * looks like a browser is ignored; every other request carries our crawler's User-Agent.
   */
  userAgent?: string;
}

// A replay of cached pages never waits on the network, so its awaits never let timers or other I/O run: a restart's EURES
// replay held the server for 116 s in one go (2026-10-06), and robots.txt checks timed out meanwhile ("robots.txt
// unreachable" for AppliTrack's boards). A cache hit lets the event loop run once 50 ms have passed since the last one did.
const YIELD_AFTER_MS = 50;
let lastYieldMs = Date.now();

async function yieldIfBusy(): Promise<void> {
  if (Date.now() - lastYieldMs < YIELD_AFTER_MS) return;
  await new Promise<void>((resolve) => setImmediate(resolve));
  lastYieldMs = Date.now();
}

/**
 * Fetches a URL for a scraper through the shared cache. The response carries
 * `fromCache` so scrapers can tell replayed pages from fresh ones.
 */
export async function scraperFetch(
  input: RequestInfo | URL,
  init?: RequestInit,
  options: ScraperFetchOptions = {},
): Promise<Response & { fromCache: boolean }> {
  const id = ++lastRequestId;
  const tracked = { url: resolveUrl(input), source: getCurrentScraperSource(), stage: 'cache', startedMs: Date.now() };
  inFlight.set(id, tracked);
  try {
    return await fetchThroughCache(input, init, options, (stage) => { tracked.stage = stage; });
  } finally {
    inFlight.delete(id);
  }
}

// Each request in flight and the step it's on, for a board walk's slow-board warning (2026-10-08: Greenhouse boards
// "still running after 120s" with nothing logged).
const inFlight = new Map<number, { url: string; source: string; stage: string; startedMs: number }>();
let lastRequestId = 0;

/** This source's requests in flight for `olderThanMs` or more: "url (step, seconds)". */
export function describeSlowRequests(source: string, olderThanMs: number): string[] {
  const now = Date.now();
  return [...inFlight.values()]
    .filter((request) => request.source === source && now - request.startedMs >= olderThanMs)
    .map((request) => `${getSafeLogUrl(request.url)} (${request.stage}, ${Math.round((now - request.startedMs) / 1000)}s)`);
}

async function fetchThroughCache(
  input: RequestInfo | URL,
  init: RequestInit | undefined,
  options: ScraperFetchOptions,
  stage: (name: string) => void,
): Promise<Response & { fromCache: boolean }> {
  const url = resolveUrl(input);
  const method = normalizeMethod(input, init);
  const policy = resolveScraperHttpCachePolicy();
  const source = getCurrentScraperSource();
  let request = withOurIdentity(input, init, options.userAgent);
  const log: typeof logHttp = (...args) => {
    if (!options.quiet) logHttp(...args);
  };

  if (!shouldCacheUrl(url)) {
    log('UNCACHEABLE', policy, method, url, '-');
    return attachFromCacheFlag(await fetch(input, request), false);
  }

  const cacheKey = await buildCacheKey(input, init, options.cacheScope);
  const cached = policy.mode === 'refresh' || options.noStore ? null : await loadCacheEntry(cacheKey);
  if (cached && isCachedPageFresh(cached.cachedAt, policy) && (!options.accept || options.accept(Number(cached.status), cached.bodyText))) {
    recordUrlCacheHit(source);
    log('HIT', policy, method, url, `${cached.status} age=${formatAge(Date.now() - cached.cachedAt)}`);
    const response = attachFromCacheFlag(makeResponseFromCacheEntry(cached), true);
    cachedResponses.add(response);
    await yieldIfBusy();
    return response;
  }

  if (policy.mode === 'offline') {
    log('OFFLINE-MISS', policy, method, url, '-');
    throw new ScraperHttpCacheOfflineMissError(getSafeLogUrl(url));
  }

  // robots.txt decides before anything is sent (pages already cached above were fetched earlier).
  stage('robots');
  const robots = await checkRobots(new URL(url));
  if (!robots.allowed) {
    const origin = new URL(url).origin;
    if (!robotsLoggedOrigins.has(origin)) {
      robotsLoggedOrigins.add(origin);
      log('ROBOTS', policy, method, url, `skipped: ${robots.rule ?? 'disallowed'} (logged once per site)`);
    }
    throw new RobotsDisallowedError(getSafeLogUrl(url), robots.rule);
  }

  const activeHostRateLimit = getActiveHostRateLimit(url);
  if (activeHostRateLimit) {
    log('COOLDOWN', policy, method, url, `host=${getRateLimitKey(url)} ${Math.round((activeHostRateLimit.untilMs - Date.now()) / 1000)}s left`);
    throw new RateLimitedScrapeError(activeHostRateLimit.status, url, method);
  }

  stage('turn');
  request = await waitForTurn(url, method, request);
  recordUrlCacheMiss(source);
  const outcome: HttpLogOutcome = policy.mode === 'refresh' ? 'REFRESH' : cached ? 'STALE' : 'MISS';
  const startedAtMs = Date.now();
  let response: Response;
  stage('fetch');
  try {
    response = await fetch(input, request);
  } catch (error) {
    log('ERROR', policy, method, url, String((error as Error)?.message ?? error));
    throw error;
  }

  if (response.status === 429 || (isRateLimitedStatus(response.status) && shouldTreat403AsRateLimit())) {
    markHostRateLimited(url, response.status);
    log('RATE-LIMITED', policy, method, url, `${response.status} host=${getRateLimitKey(url)} cooldown=${Math.round(getRateLimitCooldownMs() / 1000)}s`);
    throw new RateLimitedScrapeError(response.status, url, method);
  }

  if (options.noStore) {
    log(outcome, policy, method, url, `${response.status} ${Date.now() - startedAtMs}ms (not stored)`);
    return attachFromCacheFlag(response, false);
  }

  // The body is read once, and the caller gets a response made from those bytes. (A clone read beside the unread original
  // stalled once the original's buffer filled: the split stream waits for its slower half, and the request's time limit no
  // longer applies once the response has arrived; 2026-10-08: Greenhouse boards waiting in "body" for 257 s, until every
  // worker of the walk was.) A body that fails to arrive whole is never stored as an empty page: its error is the caller's.
  stage('body');
  let bytes: ArrayBuffer | null = null;
  let cutOff: unknown = null;
  try {
    bytes = await readBodyWithin(response, BODY_READ_LIMIT_MS);
  } catch (error) {
    cutOff = error;
  }
  const bodyText = bytes ? new TextDecoder().decode(bytes) : '';
  const now = Date.now();
  const entry: CachedHttpResponse = {
    cacheKey,
    url: getSafeLogUrl(url),
    method,
    status: response.status,
    statusText: response.statusText,
    headers: toHeaderRecord(response.headers),
    bodyText,
    cachedAt: now,
    expiresAt: now + policy.ttlMs,
    networkError: false,
    source: policy.source,
  };
  // Server errors / throttling are never replayed, so there's no point storing them.
  if (bytes && isReplayableCacheEntry(entry) && (!options.accept || options.accept(entry.status, bodyText))) {
    stage('save');
    await saveCacheEntry(entry).catch(skipWhenBusy);
  }
  log(outcome, policy, method, url, `${response.status} ${now - startedAtMs}ms ${bytes ? formatBytes(bytes.byteLength) : `body cut off (${String((cutOff as Error)?.message ?? cutOff)})`}`);
  if (!bytes) throw cutOff;
  const fetched = new Response(NULL_BODY_STATUSES.has(response.status) ? null : bytes, {
    status: response.status,
    statusText: response.statusText,
    headers: response.headers,
  });
  Object.defineProperty(fetched, 'url', { value: response.url, enumerable: true });
  return attachFromCacheFlag(fetched, false);
}

// Statuses whose responses can't carry a body (the Response constructor refuses one).
const NULL_BODY_STATUSES = new Set([101, 103, 204, 205, 304]);

// How long a body may take to arrive once its response has. A request's time limit doesn't always reach a body that stalls
// part way (2026-10-08: Discord's and Dropbox's Greenhouse boards waited in "body" for over 500 s with a 30 s limit, a single
// read and no clone), so the body is read a chunk at a time under a deadline of its own, and cancelled when it passes.
const BODY_READ_LIMIT_MS = 60_000;

/** A response's body, read a chunk at a time under a deadline of its own (cancelled when it passes). Callers reading a
 * noStore response themselves use it too: that response comes back before this file reads its body. */
export async function readBodyWithin(response: Response, limitMs: number): Promise<ArrayBuffer> {
  if (!response.body) return new ArrayBuffer(0);
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  let timer: NodeJS.Timeout | undefined;
  const deadline = new Promise<'deadline'>((resolve) => { timer = setTimeout(() => resolve('deadline'), limitMs); });
  try {
    for (;;) {
      const next = await Promise.race([reader.read(), deadline]);
      if (next === 'deadline') {
        void reader.cancel().catch(() => undefined);
        throw new DOMException(`The body did not arrive within ${Math.round(limitMs / 1000)} s (aborted due to timeout)`, 'TimeoutError');
      }
      if (next.done) break;
      chunks.push(next.value);
      size += next.value.byteLength;
    }
  } finally {
    clearTimeout(timer);
  }
  const body = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    body.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return body.buffer;
}

// The command-line tools share the running server's database: when the server holds the write lock past busy_timeout,
// the page goes uncached rather than the fetch failing.
function skipWhenBusy(error: unknown): void {
  const { errcode, message } = (error ?? {}) as { errcode?: number; message?: string };
  if (errcode === 5 || /database is locked/i.test(String(message ?? ''))) return;
  throw error;
}

export function isCachedHttpResponse(response: Response): boolean {
  return cachedResponses.has(response);
}

export function shouldSkipParsingCachedHttpPages(): boolean {
  return isEnabled(process.env[SKIP_CACHED_HTTP_PAGES_ENV], true);
}

export function getRateLimitCacheStatus(): {
  activeHosts: number;
  cooldownMs: number;
  grouping: string;
} {
  return {
    activeHosts: rateLimitedHosts.size,
    cooldownMs: getRateLimitCooldownMs(),
    grouping: 'registrable-domain',
  };
}

export function resetRateLimitCache(): void {
  rateLimitedHosts.clear();
  nextRequestAtByKey.clear();
}

export interface CachedPageCutoff {
  /** null = untagged pages saved before per-source tagging. */
  source: string | null;
  ttlMs: number;
  mode: ScraperHttpCacheMode;
  cachedBeforeMs: number;
}

/**
 * For each source in the cache, the age past which its pages count as expired
 * under the current policy. Untagged pages can be replayed by any source, so they
 * are kept for the longest TTL in use.
 */
export function getCachedPageCutoffs(nowMs = Date.now()): CachedPageCutoff[] {
  const sources = listScraperHttpCacheSources();
  const cutoffs: CachedPageCutoff[] = sources.flatMap((source) => {
    if (source === null) return [];
    const policy = resolveScraperHttpCachePolicyForSource(source);
    return [{ source, ttlMs: policy.ttlMs, mode: policy.mode, cachedBeforeMs: nowMs - policy.ttlMs }];
  });
  if (sources.includes(null)) {
    const fallback = resolveDefaultScraperHttpCachePolicy();
    const ttlMs = Math.max(fallback.ttlMs, ...cutoffs.map((cutoff) => cutoff.ttlMs));
    cutoffs.push({ source: null, ttlMs, mode: fallback.mode, cachedBeforeMs: nowMs - ttlMs });
  }
  return cutoffs;
}

/** Deletes pages older than their source's current TTL; sources in offline mode keep everything. */
export function pruneCachedPagesPastTtl(nowMs = Date.now()): number {
  return deleteCachedPagesOlderThan(getCachedPageCutoffs(nowMs).filter((cutoff) => cutoff.mode !== 'offline'));
}

/** Called once at the start of a scrape: prunes pages past their TTL and logs the policy. */
export function startScraperHttpCacheRun(): void {
  const pruned = pruneCachedPagesPastTtl();
  const rateLimitCache = getRateLimitCacheStatus();
  console.log(
    `[ScraperHttpCache] ${describeGlobalScraperHttpCachePolicy()} cachedPages=${peekHttpCacheDatabaseEntryCount() ?? 'not counted'}` +
    ` prunedPastTtl=${pruned} rateLimitCooldownMs=${rateLimitCache.cooldownMs} log=${getHttpLogLevel()}`,
  );
}
