import type { DatabaseSync } from 'node:sqlite';
import { getCacheDb } from '../../database/connection.js';
import { buildScrapedJobKey } from '../core/JobKey.js';
import { normalizeJobsWithCoordinates } from '../core/PortalIngestionUtils.js';
import type { ScrapedJob } from '../core/ScrapedJob.js';
import { readAnyCache, writeScrapedJobs } from '../db/ScrapedJobsDb.js';
import { scrapeLog } from '../core/ScrapeLog.js';
import { removeJobs } from '../db/SourcePurge.js';
import {
  fetchNavAd, fetchNavFeedPage, mapNavAd, NAV_COMPONENT, navFeedToken,
  type NavAdEntry, type NavFeedItem, type NavFeedResponse,
} from './NavFeedAPI.js';

// Keeps NAV's ads current, as NAV's API terms require (NavFeedAPI.ts). A reader follows the feed from
// where it stopped: an ad the feed marks inactive is deleted at once, and an active or changed one is
// queued. A worker fetches queued ads, newest change first, in short turns, so a removal never waits
// behind a long queue. At the end of the feed it polls every 2 minutes with the page's ETag, as NAV's
// documentation suggests (navikt.github.io/pam-stilling-feed). The first sync starts 6 months back: "an
// ad can never be active for more than 6 months". If the feed can't be read for a day, every NAV ad is
// taken down until it can, since we could no longer promise they're current.

const FIRST_SYNC_LOOKBACK_MS = 183 * 24 * 60 * 60 * 1000;
const POLL_MS = 2 * 60 * 1000;
const RETRY_MS = 5 * 60 * 1000;
/** How long the worker fetches before the reader looks for removals again. */
const FETCH_TURN_MS = 60 * 1000;
const FETCH_DELAY_MS = 500;
const PAGE_DELAY_MS = 1_000;
const MAX_OUT_OF_SYNC_MS = 24 * 60 * 60 * 1000;
const KEEP_INACTIVE_MS = 7 * 30 * 24 * 60 * 60 * 1000;
const LOG_EVERY_MS = 10 * 60 * 1000;

/** What the sync remembers between runs. */
export interface NavSyncStore {
  get(key: string): string | null;
  set(key: string, value: string): void;
  /** Records an active ad's latest change and queues it for fetching. */
  queue(uuid: string, modifiedMs: number): void;
  /** Records that an ad is inactive; true when we had it saved. */
  retire(uuid: string, modifiedMs: number): boolean;
  /** Queued ads, newest change first. */
  queued(limit: number): string[];
  queuedCount(): number;
  markSaved(uuid: string): void;
  savedUuids(): string[];
  /** After everything was taken down: the ads still active are queued again. */
  requeueSaved(): void;
  forgetInactiveBefore(ms: number): void;
}

export interface NavSyncDeps {
  store: NavSyncStore;
  fetchPage(path: string, options: { since?: string | null; etag?: string | null }): Promise<NavFeedResponse>;
  fetchAd(uuid: string): Promise<NavAdEntry | null>;
  save(jobs: ScrapedJob[]): Promise<void>;
  remove(uuids: string[]): Promise<void>;
  now(): number;
  sleep(ms: number): Promise<void>;
}

export interface NavSyncCounts {
  saved: number;
  removed: number;
}

const FEED_START = '/api/v1/feed';

/** Follows the feed from where it stopped to its end; returns how many saved ads it took down. */
export async function readNavFeed(deps: NavSyncDeps): Promise<number> {
  const { store } = deps;
  let removed = 0;
  let path = store.get('cursor');
  // The first request names a start time; later ones are conditional on the page we stopped at.
  let options: { since?: string | null; etag?: string | null } = path
    ? { since: store.get('last_modified'), etag: store.get('etag') }
    : { since: new Date(deps.now() - FIRST_SYNC_LOOKBACK_MS).toUTCString() };
  path ??= FEED_START;
  for (;;) {
    const response = await deps.fetchPage(path, options);
    if (response.status === 304) break;
    const { page } = response;
    const here = page.feed_url || `${FEED_START}/${page.id}`;
    // Re-reading the page we stopped in: carry on after its last item we handled.
    const lastHandled = here === store.get('cursor') ? store.get('last_item') : null;
    const start = lastHandled ? page.items.findIndex((item) => item.id === lastHandled) + 1 : 0;
    removed += await handleItems(deps, page.items.slice(start));
    store.set('last_item', page.items.at(-1)?.id ?? lastHandled ?? '');
    if (page.next_url) {
      store.set('cursor', page.next_url);
      store.set('last_item', '');
      store.set('etag', '');
      store.set('last_modified', '');
      path = page.next_url;
      options = {};
      await deps.sleep(PAGE_DELAY_MS);
      continue;
    }
    // The end of the feed: remember this page and its ETag to poll it.
    store.set('cursor', here);
    store.set('etag', response.etag ?? '');
    store.set('last_modified', response.lastModified ?? '');
    break;
  }
  store.set('last_read_ms', String(deps.now()));
  return removed;
}

async function handleItems(deps: NavSyncDeps, items: NavFeedItem[]): Promise<number> {
  // An ad's last item in the page is its current state.
  const latest = new Map<string, NavFeedItem>();
  for (const item of items) latest.set(item._feed_entry.uuid, item);
  const retired: string[] = [];
  for (const [uuid, item] of latest) {
    const modifiedMs = Date.parse(item.date_modified) || deps.now();
    if (item._feed_entry.status === 'ACTIVE') deps.store.queue(uuid, modifiedMs);
    else if (deps.store.retire(uuid, modifiedMs)) retired.push(uuid);
  }
  if (retired.length > 0) await deps.remove(retired);
  return retired.length;
}

/** Fetches queued ads for about `turnMs`: saves the active ones and takes down any no longer active. */
export async function fetchQueuedNavAds(deps: NavSyncDeps, turnMs: number): Promise<NavSyncCounts> {
  const { store } = deps;
  const until = deps.now() + turnMs;
  const counts = { saved: 0, removed: 0 };
  // Ads that failed this turn wait for the next, so one bad ad can't hold up the rest.
  const failed = new Set<string>();
  while (deps.now() < until) {
    const batch = store.queued(50 + failed.size).filter((uuid) => !failed.has(uuid));
    if (batch.length === 0) break;
    const jobs: ScrapedJob[] = [];
    const saved: string[] = [];
    const gone: string[] = [];
    let lastError: unknown = null;
    for (const uuid of batch) {
      if (deps.now() >= until) break;
      let entry: NavAdEntry | null;
      try {
        entry = await deps.fetchAd(uuid);
      } catch (error) {
        failed.add(uuid);
        lastError = error;
        await deps.sleep(FETCH_DELAY_MS);
        continue;
      }
      const job = entry?.status === 'ACTIVE' && entry.ad_content ? mapNavAd(entry.ad_content, deps.now()) : null;
      if (job) {
        jobs.push(...await normalizeJobsWithCoordinates(NAV_COMPONENT, [job]));
        saved.push(uuid);
      } else {
        gone.push(uuid);
      }
      await deps.sleep(FETCH_DELAY_MS);
    }
    if (jobs.length > 0) await deps.save(jobs);
    for (const uuid of saved) store.markSaved(uuid);
    const retired = gone.filter((uuid) => store.retire(uuid, deps.now()));
    // Not saved before, but taken down anyway in case an earlier run saved it.
    if (gone.length > 0) await deps.remove(gone);
    counts.saved += saved.length;
    counts.removed += retired.length;
    // Nothing in the batch could be read: NAV is down or turned our token away.
    if (lastError && saved.length === 0 && gone.length === 0) throw lastError;
  }
  return counts;
}

/** Takes every NAV ad down when the feed hasn't been read for a day; true when it did. */
export async function withdrawIfOutOfSync(deps: NavSyncDeps): Promise<boolean> {
  const lastRead = Number(deps.store.get('last_read_ms') || 0);
  if (deps.now() - lastRead < MAX_OUT_OF_SYNC_MS) return false;
  const saved = deps.store.savedUuids();
  if (saved.length === 0) return false;
  await deps.remove(saved);
  deps.store.requeueSaved();
  scrapeLog.warn(`[NAV] The feed hasn't been read since ${lastRead ? new Date(lastRead).toISOString() : 'ever'}: took down ${saved.length} NAV ad(s) until it can be.`);
  return true;
}

// ── Running it ──────────────────────────────────────────────────────────────

let tableReady = false;

function db(): DatabaseSync {
  const database = getCacheDb();
  if (!tableReady) {
    database.exec(`
      CREATE TABLE IF NOT EXISTS nav_feed_ads (
        uuid TEXT PRIMARY KEY,
        active INTEGER NOT NULL,
        modified_ms INTEGER NOT NULL,
        queued INTEGER NOT NULL DEFAULT 0,
        saved INTEGER NOT NULL DEFAULT 0
      );
      CREATE INDEX IF NOT EXISTS idx_nav_feed_ads_queued ON nav_feed_ads(queued, modified_ms);
      CREATE TABLE IF NOT EXISTS nav_feed_state (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
      );
    `);
    tableReady = true;
  }
  return database;
}

export const sqliteNavSyncStore: NavSyncStore = {
  get: (key) => (db().prepare('SELECT value FROM nav_feed_state WHERE key = ?').get(key) as { value?: string } | undefined)?.value || null,
  set: (key, value) => {
    db().prepare('INSERT INTO nav_feed_state (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value').run(key, value);
  },
  queue: (uuid, modifiedMs) => {
    db().prepare(`INSERT INTO nav_feed_ads (uuid, active, modified_ms, queued) VALUES (?, 1, ?, 1)
      ON CONFLICT(uuid) DO UPDATE SET active = 1, modified_ms = excluded.modified_ms, queued = 1`).run(uuid, modifiedMs);
  },
  retire: (uuid, modifiedMs) => {
    const row = db().prepare('SELECT saved FROM nav_feed_ads WHERE uuid = ?').get(uuid) as { saved?: number } | undefined;
    db().prepare(`INSERT INTO nav_feed_ads (uuid, active, modified_ms) VALUES (?, 0, ?)
      ON CONFLICT(uuid) DO UPDATE SET active = 0, modified_ms = excluded.modified_ms, queued = 0, saved = 0`).run(uuid, modifiedMs);
    return row?.saved === 1;
  },
  queued: (limit) => (db().prepare('SELECT uuid FROM nav_feed_ads WHERE queued = 1 ORDER BY modified_ms DESC LIMIT ?').all(limit) as Array<{ uuid: string }>).map((row) => row.uuid),
  queuedCount: () => Number((db().prepare('SELECT COUNT(*) AS n FROM nav_feed_ads WHERE queued = 1').get() as { n: number }).n),
  markSaved: (uuid) => {
    db().prepare('UPDATE nav_feed_ads SET queued = 0, saved = 1 WHERE uuid = ?').run(uuid);
  },
  savedUuids: () => (db().prepare('SELECT uuid FROM nav_feed_ads WHERE saved = 1').all() as Array<{ uuid: string }>).map((row) => row.uuid),
  requeueSaved: () => {
    db().exec('UPDATE nav_feed_ads SET queued = 1, saved = 0 WHERE saved = 1');
  },
  forgetInactiveBefore: (ms) => {
    db().prepare('DELETE FROM nav_feed_ads WHERE active = 0 AND modified_ms < ?').run(ms);
  },
};

function navJobKey(uuid: string): string {
  return buildScrapedJobKey({ source: NAV_COMPONENT, source_job_id: uuid } as ScrapedJob);
}

function liveDeps(token: string): NavSyncDeps {
  return {
    store: sqliteNavSyncStore,
    fetchPage: (path, options) => fetchNavFeedPage(token, path, options),
    fetchAd: (uuid) => fetchNavAd(token, uuid),
    save: (jobs) => writeScrapedJobs(NAV_COMPONENT, jobs, { markFresh: false }),
    remove: async (uuids) => {
      await removeJobs(NAV_COMPONENT, uuids.map(navJobKey));
    },
    now: () => Date.now(),
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  };
}

// One sync at a time: the background loop and the scheduled NAV run share it.
let running: Promise<unknown> = Promise.resolve();
const pendingCounts = { saved: 0, removed: 0, since: Date.now() };

/** Reads the feed to its end, then fetches queued ads for about `turnMs`. */
export function syncNavFeedOnce(turnMs = FETCH_TURN_MS): Promise<void> {
  const token = navFeedToken();
  if (!token) return Promise.resolve();
  const deps = liveDeps(token);
  const run = running.then(async () => {
    pendingCounts.removed += await readNavFeed(deps);
    const counts = await fetchQueuedNavAds(deps, turnMs);
    pendingCounts.saved += counts.saved;
    pendingCounts.removed += counts.removed;
    if (Date.now() - pendingCounts.since >= LOG_EVERY_MS && pendingCounts.saved + pendingCounts.removed > 0) {
      scrapeLog.info(`[NAV] Saved ${pendingCounts.saved} ad(s) and took down ${pendingCounts.removed} since ${new Date(pendingCounts.since).toISOString()}; ${deps.store.queuedCount()} waiting.`);
      Object.assign(pendingCounts, { saved: 0, removed: 0, since: Date.now() });
    }
  });
  running = run.catch(() => undefined);
  return run;
}

/** The NAV ads we hold now (the scheduled run hands them back so they count as seen). */
export async function currentNavJobs(): Promise<ScrapedJob[]> {
  await running;
  const saved = new Set(sqliteNavSyncStore.savedUuids());
  return ((await readAnyCache(NAV_COMPONENT)) ?? []).filter((job) => saved.has(String(job.source_job_id ?? '')));
}

let started = false;

/** Keeps NAV's ads current for as long as the server runs. Without NAV_FEED_TOKEN, only checks nothing is left out of date. */
export function startNavFeedSync(): void {
  if (started || process.env.VITEST) return;
  started = true;
  const token = navFeedToken();
  if (!token) {
    void withdrawIfOutOfSync(liveDeps('')).catch((error) => scrapeLog.error('[NAV] Could not take down out-of-date ads:', error));
    return;
  }
  const deps = liveDeps(token);
  scrapeLog.info(`[NAV] Keeping NAV's job ads current${deps.store.get('cursor') ? '' : ' (the first sync reads the last 6 months of the feed)'}.`);
  void (async () => {
    let lastFailureLogMs = 0;
    let lastPruneMs = 0;
    for (;;) {
      try {
        await syncNavFeedOnce();
        if (Date.now() - lastPruneMs > 60 * 60 * 1000) {
          deps.store.forgetInactiveBefore(Date.now() - KEEP_INACTIVE_MS);
          lastPruneMs = Date.now();
        }
        // A queue still waiting gets the next turn straight away.
        await deps.sleep(deps.store.queuedCount() > 0 ? 1_000 : POLL_MS);
      } catch (error) {
        if (Date.now() - lastFailureLogMs > 60 * 60 * 1000) {
          scrapeLog.warn('[NAV] Could not read the feed; trying again every few minutes:', String((error as Error)?.message ?? error));
          lastFailureLogMs = Date.now();
        }
        await withdrawIfOutOfSync(deps).catch(() => false);
        await deps.sleep(RETRY_MS);
      }
    }
  })();
}
