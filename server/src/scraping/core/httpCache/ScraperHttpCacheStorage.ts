import path from 'node:path';
import { createHash } from 'node:crypto';
import { existsSync, promises as fs } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { gunzipSync, gzipSync } from 'node:zlib';

import { hasRateLimitErrorMessage, isRateLimitedStatus } from './ScraperHttpErrors.js';
import {
  deleteScraperHttpCacheRow,
  deleteScraperHttpCacheRowsCachedBefore,
  getCacheDb,
  readScraperHttpCacheRow,
  scraperHttpCacheRowExists,
  upsertScraperHttpCacheRow,
} from '../../../database/CacheDatabase.js';
import { isSqlOnlyCacheLoadingEnabled } from '../../../utils/SqlOnlyCacheLoading.js';

export const NETWORK_FAILURE_STATUS = 599;
// Bodies at least this big are stored gzip-compressed (ATS/JSON pages shrink 5-10x).
const COMPRESS_MIN_BYTES = 1024;
const moduleDir = path.dirname(fileURLToPath(import.meta.url));
// Pre-SQLite JSON cache files; still read (and promoted into SQLite) when not in SQL-only mode.
const LEGACY_HTTP_CACHE_DIR = path.resolve(moduleDir, '../../../../cache/http');
let cachedDatabaseEntryCount: number | null = null;

export interface CachedHttpResponse {
  cacheKey: string;
  url: string;
  method: string;
  status: number;
  statusText: string;
  headers: Record<string, string>;
  bodyText: string;
  cachedAt: number;
  expiresAt: number;
  networkError: boolean;
  errorMessage?: string;
  /** Scraper component that fetched the page. */
  source?: string;
}

function hashValue(input: string): string {
  return createHash('sha1').update(input).digest('hex');
}

function getLegacyCacheFilePath(cacheKey: string): string {
  return path.join(LEGACY_HTTP_CACHE_DIR, `${hashValue(cacheKey)}.json`);
}

function fromDatabaseRow(row: ReturnType<typeof readScraperHttpCacheRow>): CachedHttpResponse | null {
  if (!row) {
    return null;
  }

  let headers: Record<string, string> = {};
  try {
    headers = JSON.parse(row.headersJson) as Record<string, string>;
  } catch {
    return null;
  }

  let bodyText = row.bodyText;
  if (row.bodyGzip) {
    try {
      bodyText = gunzipSync(row.bodyGzip).toString('utf8');
    } catch {
      return null;
    }
  }

  return {
    cacheKey: row.cacheKey,
    url: row.url,
    method: row.method,
    status: row.status,
    statusText: row.statusText,
    headers,
    bodyText,
    cachedAt: row.cachedAtMs,
    expiresAt: row.expiresAtMs,
    networkError: row.networkError,
    errorMessage: row.errorMessage || undefined,
    source: row.source || undefined,
  };
}

function toDatabaseRow(entry: CachedHttpResponse) {
  const body = entry.bodyText ?? '';
  const compress = Buffer.byteLength(body, 'utf8') >= COMPRESS_MIN_BYTES;
  return {
    cacheKey: entry.cacheKey,
    url: entry.url,
    method: entry.method,
    status: entry.status,
    statusText: entry.statusText,
    headersJson: JSON.stringify(entry.headers || {}),
    bodyText: compress ? '' : body,
    bodyGzip: compress ? gzipSync(body, { level: 5 }) : null,
    cachedAtMs: entry.cachedAt,
    expiresAtMs: entry.expiresAt,
    networkError: entry.networkError,
    errorMessage: entry.errorMessage || '',
    source: entry.source || '',
  };
}

// Answers about the caller's credentials or quota, not the page: replaying them would
// keep a source looking broken after its key is fixed.
const CREDENTIAL_STATUSES = new Set([401, 402, 407]);

/**
 * Whether a stored response may be replayed at all. Freshness (TTL / mode) is
 * decided separately by ScraperHttpCachePolicy. Failures, server errors,
 * throttling and credential/quota responses are never replayed.
 */
export function isReplayableCacheEntry(entry: CachedHttpResponse): boolean {
  const status = Number(entry.status || 0);
  return !entry.networkError
    && status !== NETWORK_FAILURE_STATUS
    && status < 500
    && !CREDENTIAL_STATUSES.has(status)
    && !isRateLimitedStatus(status)
    && !hasRateLimitErrorMessage(entry.errorMessage);
}

export async function getHttpCacheEntryCount(): Promise<number> {
  return getHttpCacheDatabaseEntryCount();
}

/** The count when it's already known, without counting the table (a scrape start's log line: counting took ~7 s, 2026-10-17). */
export function peekHttpCacheDatabaseEntryCount(): number | null {
  return cachedDatabaseEntryCount;
}

export function getHttpCacheDatabaseEntryCount(): number {
  if (cachedDatabaseEntryCount !== null) {
    return cachedDatabaseEntryCount;
  }

  cachedDatabaseEntryCount = Number(
    getCacheDb().prepare('SELECT COUNT(*) AS count FROM scraper_http_cache').get()?.count ?? 0,
  );
  return cachedDatabaseEntryCount;
}

export function toHeaderRecord(headers: Headers): Record<string, string> {
  const record: Record<string, string> = {};
  for (const [key, value] of headers.entries()) {
    record[key] = value;
  }
  return record;
}

function toHeadersInit(headers: Record<string, string>): HeadersInit {
  return Object.entries(headers || {});
}

export function normalizeMethod(input: RequestInfo | URL, init?: RequestInit): string {
  if (init?.method) return String(init.method).toUpperCase();
  if (input instanceof Request) return String(input.method || 'GET').toUpperCase();
  return 'GET';
}

async function readBodySignature(input: RequestInfo | URL, init?: RequestInit): Promise<string> {
  const body = init?.body;
  if (typeof body === 'string') return body;
  if (body instanceof URLSearchParams) return body.toString();
  if (body instanceof Uint8Array || body instanceof ArrayBuffer) {
    const bytes = body instanceof Uint8Array ? body.length : body.byteLength;
    return `binary:${bytes}`;
  }
  if (body && typeof body === 'object') return String(body);
  if (input instanceof Request) {
    try {
      return await input.clone().text();
    } catch {
      return '';
    }
  }
  return '';
}

export function resolveUrl(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.toString();
  return input.url;
}

export async function buildCacheKey(input: RequestInfo | URL, init?: RequestInit, cacheScope?: string): Promise<string> {
  const url = resolveUrl(input);
  const method = normalizeMethod(input, init);
  const scope = cacheScope ? `::scope=${cacheScope}` : '';
  if (method === 'GET') return `${url}${scope}`;
  const signature = await readBodySignature(input, init);
  return `${url}::${method}::${hashValue(signature)}${scope}`;
}

export async function saveCacheEntry(entry: CachedHttpResponse): Promise<void> {
  const existed = scraperHttpCacheRowExists(entry.cacheKey);
  upsertScraperHttpCacheRow(toDatabaseRow(entry));
  if (!existed && cachedDatabaseEntryCount !== null) {
    cachedDatabaseEntryCount += 1;
  }
}

/** Returns a replayable stored response (fresh or not); unusable rows are deleted. */
export async function loadCacheEntry(cacheKey: string): Promise<CachedHttpResponse | null> {
  const databaseEntry = fromDatabaseRow(readScraperHttpCacheRow(cacheKey));
  if (databaseEntry) {
    if (isReplayableCacheEntry(databaseEntry)) {
      return databaseEntry;
    }
    deleteScraperHttpCacheRow(cacheKey);
    if (cachedDatabaseEntryCount !== null) {
      cachedDatabaseEntryCount = Math.max(0, cachedDatabaseEntryCount - 1);
    }
    return null;
  }

  if (isSqlOnlyCacheLoadingEnabled()) {
    return null;
  }

  // An async file read waits for a thread of libuv's small pool (4 by default), which DNS lookups and decompression share,
  // and a request's time limit can't cancel it: with the pool busy, a cache miss could wait here for minutes (2026-10-08:
  // Greenhouse boards still running after 2 minutes, before any request went out). Most misses have no legacy file
  // (54,235 are left): a stat answers those at once.
  const legacyFile = getLegacyCacheFilePath(cacheKey);
  if (!existsSync(legacyFile)) return null;
  try {
    const parsed = JSON.parse(await fs.readFile(legacyFile, 'utf8')) as CachedHttpResponse;
    if (!parsed || parsed.cacheKey !== cacheKey || !isReplayableCacheEntry(parsed)) return null;
    await saveCacheEntry(parsed);
    return parsed;
  } catch {
    return null;
  }
}

/** Deletes each source's pages cached before its cutoff (source null = untagged pages). */
export function deleteCachedPagesOlderThan(cutoffs: Array<{ source: string | null; cachedBeforeMs: number }>): number {
  let deleted = 0;
  for (const cutoff of cutoffs) {
    deleted += deleteScraperHttpCacheRowsCachedBefore(cutoff.source, cutoff.cachedBeforeMs);
  }
  if (deleted > 0) {
    cachedDatabaseEntryCount = null;
  }
  return deleted;
}

const NULL_BODY_STATUSES = new Set([101, 204, 205, 304]);

export function makeResponseFromCacheEntry(entry: CachedHttpResponse): Response {
  const status = Math.max(200, Math.min(599, Number(entry.status) || NETWORK_FAILURE_STATUS));
  return new Response(NULL_BODY_STATUSES.has(status) ? null : entry.bodyText ?? '', {
    status,
    statusText: entry.statusText || 'Cached Response',
    headers: toHeadersInit(entry.headers),
  });
}

export function shouldCacheUrl(url: string): boolean {
  return /^https?:\/\//i.test(url);
}
