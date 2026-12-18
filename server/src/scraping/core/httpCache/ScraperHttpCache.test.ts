import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { deleteScraperHttpCacheRows, getCacheDb } from '../../../database/CacheDatabase.js';
import { runWithScrapeRunContext } from '../ScrapeRunContext.js';
import { ScraperHttpCacheOfflineMissError, getCachedPageCutoffs, scraperFetch } from './ScraperHttpCache.js';
import { deleteCachedPagesOlderThan } from './ScraperHttpCacheStorage.js';
import { DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS, resolveScraperHttpCachePolicy } from './ScraperHttpCachePolicy.js';

const HOUR_MS = 60 * 60 * 1000;
const urlPrefix = `https://cache-test.example/${Date.now()}-${Math.random().toString(36).slice(2)}/`;

function inComponent<T>(componentName: string, callback: () => Promise<T>, options: { ttlMs?: number | null } = {}): Promise<T> {
  return runWithScrapeRunContext({ componentName, deadlineMs: Date.now() + 60_000, httpCacheTtlMs: options.ttlMs ?? null }, callback);
}

describe('resolveScraperHttpCachePolicy', () => {
  const originalEnv = { ...process.env };
  afterEach(() => {
    process.env = { ...originalEnv };
  });

  it('uses the component TTL, falling back to the 7 day default', async () => {
    delete process.env.SCRAPER_HTTP_CACHE_TTL_HOURS;
    expect(resolveScraperHttpCachePolicy().ttlMs).toBe(DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS);
    const policy = await inComponent('Greenhouse', async () => resolveScraperHttpCachePolicy(), { ttlMs: 24 * HOUR_MS });
    expect(policy).toEqual({ source: 'Greenhouse', ttlMs: 24 * HOUR_MS, mode: 'normal' });
  });

  it('lets env override the TTL globally and per source', async () => {
    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS = '12';
    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS_GREENHOUSE = '48';
    const greenhouse = await inComponent('Greenhouse', async () => resolveScraperHttpCachePolicy(), { ttlMs: HOUR_MS });
    const lever = await inComponent('Lever', async () => resolveScraperHttpCachePolicy(), { ttlMs: HOUR_MS });
    expect(greenhouse.ttlMs).toBe(48 * HOUR_MS);
    expect(lever.ttlMs).toBe(12 * HOUR_MS);
  });

  it('prefers a per-source mode over the global mode', async () => {
    expect((await inComponent('Lever', async () => resolveScraperHttpCachePolicy())).mode).toBe('normal');
    process.env.SCRAPER_HTTP_CACHE_MODE = 'offline';
    expect((await inComponent('Lever', async () => resolveScraperHttpCachePolicy())).mode).toBe('offline');
    process.env.SCRAPER_HTTP_CACHE_MODE_LEVER = 'refresh';
    expect((await inComponent('Lever', async () => resolveScraperHttpCachePolicy())).mode).toBe('refresh');
  });
});

describe('scraperFetch', () => {
  const originalEnv = { ...process.env };
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    // Tests set TTLs through the run context; a TTL or mode from .env would override them.
    for (const name of Object.keys(process.env)) {
      if (name.startsWith('SCRAPER_HTTP_CACHE_')) delete process.env[name];
    }
    fetchMock = vi.fn(async () => new Response(JSON.stringify({ jobs: 'x'.repeat(4_000) }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    vi.spyOn(console, 'log').mockImplementation(() => undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  });

  afterEach(() => {
    process.env = { ...originalEnv };
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    deleteScraperHttpCacheRows({ urlPrefix });
  });

  it('serves a fetched page from the cache until its TTL passes', async () => {
    const url = `${urlPrefix}ttl`;
    const first = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
    const second = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });

    expect(first.fromCache).toBe(false);
    expect(second.fromCache).toBe(true);
    expect(await second.json()).toEqual({ jobs: 'x'.repeat(4_000) });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await new Promise((resolve) => setTimeout(resolve, 5));
    const expired = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: 1 });
    expect(expired.fromCache).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('neither stores nor replays pages the scraper rejects', async () => {
    const url = `${urlPrefix}accept`;
    const accept = (status: number, body: string) => status === 200 && body.includes('jobs');
    fetchMock.mockImplementationOnce(async () => new Response('', { status: 200 }));
    const empty = await inComponent('CacheTest', () => scraperFetch(url, undefined, { accept }), { ttlMs: HOUR_MS });
    const retried = await inComponent('CacheTest', () => scraperFetch(url, undefined, { accept }), { ttlMs: HOUR_MS });
    const replayed = await inComponent('CacheTest', () => scraperFetch(url, undefined, { accept }), { ttlMs: HOUR_MS });

    expect(await empty.text()).toBe('');
    expect(retried.fromCache).toBe(false);
    expect(replayed.fromCache).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    // A page stored earlier that no longer passes is fetched again.
    const stricter = await inComponent('CacheTest', () => scraperFetch(url, undefined, { accept: () => false }), { ttlMs: HOUR_MS });
    expect(stricter.fromCache).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it('does not store a page whose body broke off', async () => {
    const url = `${urlPrefix}broken`;
    fetchMock.mockImplementationOnce(async () => new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('{"jobs":'));
        controller.error(new Error('connection reset'));
      },
    }), { status: 200 }));
    // The broken body is the caller's error (it used to come back as a response whose body couldn't be read).
    await expect(inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS })).rejects.toThrow('connection reset');
    const retried = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });

    expect(retried.fromCache).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('gives up on a body that stops arriving, whatever the request\'s own time limit', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    try {
      const url = `${urlPrefix}stalled`;
      fetchMock.mockImplementationOnce(async () => new Response(new ReadableStream({
        start(controller) {
          controller.enqueue(new TextEncoder().encode('{"jobs":'));   // and then nothing more
        },
      }), { status: 200 }));
      const pending = inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
      const failed = expect(pending).rejects.toMatchObject({ name: 'TimeoutError' });
      await vi.advanceTimersByTimeAsync(61_000);
      await failed;
    } finally {
      vi.useRealTimers();
    }
  });

  it('stores bodies compressed and tagged with the source', async () => {
    const url = `${urlPrefix}stored`;
    await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
    const row = getCacheDb().prepare('SELECT body_text, body_gzip, source, expires_at_ms - cached_at_ms AS ttl FROM scraper_http_cache WHERE url = ?')
      .get(url) as { body_text: string; body_gzip: Uint8Array | null; source: string; ttl: number };

    expect(row.body_text).toBe('');
    expect(row.body_gzip?.byteLength).toBeLessThan(500);
    expect(row.source).toBe('CacheTest');
    expect(row.ttl).toBe(HOUR_MS);
  });

  it('always goes back to the network in refresh mode', async () => {
    const url = `${urlPrefix}refresh`;
    await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
    process.env.SCRAPER_HTTP_CACHE_MODE_CACHETEST = 'refresh';
    const refreshed = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
    expect(refreshed.fromCache).toBe(false);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it('never touches the network in offline mode', async () => {
    const url = `${urlPrefix}offline`;
    process.env.SCRAPER_HTTP_CACHE_MODE_CACHETEST = 'offline';
    await expect(inComponent('CacheTest', () => scraperFetch(url)))
      .rejects.toBeInstanceOf(ScraperHttpCacheOfflineMissError);
    expect(fetchMock).not.toHaveBeenCalled();

    delete process.env.SCRAPER_HTTP_CACHE_MODE_CACHETEST;
    await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: 1 });
    await new Promise((resolve) => setTimeout(resolve, 5));
    process.env.SCRAPER_HTTP_CACHE_MODE_CACHETEST = 'offline';
    const replayed = await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: 1 });
    expect(replayed.fromCache).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('prunes by the TTL in force now, not the expiry a page was saved with', async () => {
    const url = `${urlPrefix}prune`;
    await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: 1 });
    await new Promise((resolve) => setTimeout(resolve, 5));
    const countRows = () => (getCacheDb().prepare('SELECT COUNT(*) AS count FROM scraper_http_cache WHERE url = ?').get(url) as { count: number }).count;

    // Saved with a 1ms TTL, but CacheTest's current TTL is the 7 day default: kept.
    const kept = getCachedPageCutoffs().find((cutoff) => cutoff.source === 'CacheTest')!;
    expect(kept.ttlMs).toBe(DEFAULT_SCRAPER_HTTP_CACHE_TTL_MS);
    deleteCachedPagesOlderThan([kept]);
    expect(countRows()).toBe(1);

    process.env.SCRAPER_HTTP_CACHE_TTL_HOURS_CACHETEST = '0';
    const dropped = getCachedPageCutoffs().find((cutoff) => cutoff.source === 'CacheTest')!;
    deleteCachedPagesOlderThan([dropped]);
    expect(countRows()).toBe(0);
  });

  it.each([503, 401, 402])('does not store %s responses', async (status) => {
    const url = `${urlPrefix}error-${status}`;
    fetchMock.mockResolvedValueOnce(new Response('nope', { status }));
    await inComponent('CacheTest', () => scraperFetch(url), { ttlMs: HOUR_MS });
    const count = getCacheDb().prepare('SELECT COUNT(*) AS count FROM scraper_http_cache WHERE url = ?').get(url) as { count: number };
    expect(count.count).toBe(0);
  });
});
