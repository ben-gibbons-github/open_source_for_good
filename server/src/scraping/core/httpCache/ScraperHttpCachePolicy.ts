import { COMPONENT_OVERRIDES } from '../main/scrapeComponentConfig.js';
import { getCurrentScraperSource } from '../ScrapeDebugTelemetry.js';
import { getScrapeHttpCacheSettings } from '../ScrapeRunContext.js';

/**
 * The single place that decides when a scraper goes back to the network for a
 * page it has fetched before.
 *
 * TTL, most specific first:
 *   SCRAPER_HTTP_CACHE_TTL_HOURS_<SOURCE>   e.g. SCRAPER_HTTP_CACHE_TTL_HOURS_GREENHOUSE=48
 *   SCRAPER_HTTP_CACHE_TTL_HOURS            every source
 *   the component's httpCacheTtlMs, else its refreshIntervalMs (scrapeComponentConfig)
 *   7 days
 *
 * Mode, most specific first: SCRAPER_HTTP_CACHE_MODE_<SOURCE>, SCRAPER_HTTP_CACHE_MODE, normal.
 *   normal:  serve a cached page while it's within its TTL, otherwise fetch and store it
 *   refresh: always fetch from the network and overwrite the cached page
 *   offline: never touch the network; serve whatever is cached (even past its TTL) or fail
 *
 * Re-running a scraper (restart, npm run dev, reloadCache) doesn't change any of
 * this: pages within their TTL are replayed. To refetch sooner, use refresh mode or
 * `npm run http-cache -- purge`.
 *
 * Freshness and pruning use the TTL in force now, not the one a page was saved
 * with, so raising or lowering a TTL applies to pages already cached.
 */
export type ScraperHttpCacheMode = 'normal' | 'refresh' | 'offline';

export const DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS = 7 * 24 * 60 * 60 * 1000;
const HOUR_MS = 60 * 60 * 1000;
const MODES: ScraperHttpCacheMode[] = ['normal', 'refresh', 'offline'];

export interface ScraperHttpCachePolicy {
  source: string;
  ttlMs: number;
  mode: ScraperHttpCacheMode;
}

export function toSourceEnvSuffix(source: string): string {
  return source.replace(/[^A-Za-z0-9]+/g, '_').toUpperCase();
}

function readHoursEnv(name: string): number | null {
  const raw = process.env[name];
  if (raw === undefined || raw.trim() === '') return null;
  const hours = Number(raw);
  return Number.isFinite(hours) && hours >= 0 ? hours * HOUR_MS : null;
}

function readModeEnv(name: string): ScraperHttpCacheMode | null {
  const raw = String(process.env[name] ?? '').trim().toLowerCase();
  return (MODES as string[]).includes(raw) ? raw as ScraperHttpCacheMode : null;
}

function resolvePolicy(source: string, componentTtlMs: number | null): ScraperHttpCachePolicy {
  const suffix = toSourceEnvSuffix(source);
  return {
    source,
    ttlMs: readHoursEnv(`SCRAPER_HTTP_CACHE_TTL_HOURS_${suffix}`)
      ?? readHoursEnv('SCRAPER_HTTP_CACHE_TTL_HOURS')
      ?? componentTtlMs
      ?? DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS,
    mode: readModeEnv(`SCRAPER_HTTP_CACHE_MODE_${suffix}`) ?? readModeEnv('SCRAPER_HTTP_CACHE_MODE') ?? 'normal',
  };
}

/** Policy for the request being made now (the running component's, when inside a scrape). */
export function resolveScraperHttpCachePolicy(): ScraperHttpCachePolicy {
  const settings = getScrapeHttpCacheSettings();
  return resolvePolicy(settings?.componentName || getCurrentScraperSource(), settings?.ttlMs ?? null);
}

/** Policy a source's requests get during a scrape, for use outside one (pruning, the CLI). */
export function resolveScraperHttpCachePolicyForSource(source: string): ScraperHttpCachePolicy {
  const override = COMPONENT_OVERRIDES[source];
  return resolvePolicy(source, override?.httpCacheTtlMs ?? override?.refreshIntervalMs ?? null);
}

/** Policy with no source-specific settings: SCRAPER_HTTP_CACHE_TTL_HOURS / _MODE or the defaults. */
export function resolveDefaultScraperHttpCachePolicy(): ScraperHttpCachePolicy {
  return {
    source: '',
    ttlMs: readHoursEnv('SCRAPER_HTTP_CACHE_TTL_HOURS') ?? DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS,
    mode: readModeEnv('SCRAPER_HTTP_CACHE_MODE') ?? 'normal',
  };
}

const DAY_MS = 24 * HOUR_MS;

/**
 * A cache scope for requests whose URL never changes but whose results do (newest
 * postings, recent-days searches, whole-catalogue scans). Passed to scraperFetch, it
 * makes each period's request a new page: fetched once per period, replayed within it.
 */
export function cacheScopeForDays(days: number, nowMs = Date.now()): string {
  const periodDays = Math.max(1, Math.floor(days));
  return `${periodDays}d-${Math.floor(nowMs / (periodDays * DAY_MS))}`;
}

export function isCachedPageFresh(cachedAtMs: number, policy: ScraperHttpCachePolicy, nowMs = Date.now()): boolean {
  if (policy.mode === 'offline') return true;
  if (policy.mode === 'refresh') return false;
  return nowMs - cachedAtMs < policy.ttlMs;
}

export function describeGlobalScraperHttpCachePolicy(): string {
  const ttlMs = readHoursEnv('SCRAPER_HTTP_CACHE_TTL_HOURS');
  return [
    `mode=${readModeEnv('SCRAPER_HTTP_CACHE_MODE') ?? 'normal'}`,
    `ttl=${ttlMs === null ? 'per-component (default 7d)' : `${ttlMs / HOUR_MS}h for every source`}`,
  ].join(' ');
}
