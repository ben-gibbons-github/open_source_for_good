import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { deleteScraperHttpCacheRowsForSource } from '../../database/CacheDatabase.js';
import { CACHE_DB_FILE } from '../../database/connection.js';
import { SEARCH_INDEX_FILE } from '../../searchIndex/searchIndexPaths.js';
import { BLOCKED_SOURCES, EMPLOYER_BLOCKS, PARTIAL_PURGE_RULES, UNLIST_WHEN_UNSEEN_MS } from '../core/SourceCompliance.js';
import { adpPostingKey } from '../ats/AdpWorkforceNowAPI.js';
import { deleteComponentCacheState, deleteLegacyCacheFiles, deleteScrapedJobRows, selectJobIdentities, selectJobPagesOnHosts, selectScrapedJobKeys, selectStoredComponentNames, selectUnlistedJobKeys } from './ScrapedJobsDb.js';

// Deletes jobs we may not keep (see SourceCompliance.ts): every stored job of a blocked source, with
// its cached pages and old JSON cache files; the stored jobs PARTIAL_PURGE_RULES pick out; the jobs of
// employers in EMPLOYER_BLOCKS; and postings a source that must stay current no longer lists. (The page
// checks in pageSignals/ remove the jobs they find refused as they go.) Rows go from the jobs DB and the search index together, in
// chunks, yielding between them so the server keeps answering. Running it again finds nothing new.

const CHUNK = 1_000;
const MARKER_DIR = path.join(path.dirname(CACHE_DB_FILE), 'source-purge');

function yieldToEventLoop(): Promise<void> {
  return new Promise<void>((resolve) => setImmediate(resolve));
}

async function removeFromIndex(componentName: string, keys: readonly string[]): Promise<void> {
  if (!existsSync(SEARCH_INDEX_FILE)) return;
  const { getSearchIndex } = await import('../../searchIndex/searchIndexRuntime.js');
  getSearchIndex()?.store.remove(componentName, keys);
}

/** Marks these jobs closed (their page is gone) or open again in the search index; returns how many changed. */
// It no longer drops PageSignalsStore's closed-page set (2026-10-17, the server optimizer): its one caller marks a job after
// recordPageCheck has recorded that page's outcome, which updates the set in place (since 51324c98b), so the set already
// matches the table; dropping it made the next indexed job read all ~117,000 gone pages again, after nearly every page
// check (2-6 s of every 30 s in profiles, in ~1 s blocks). Checks recorded by another process reach it within its
// 15 minutes, as designed.
export async function markJobsClosed(componentName: string, keys: readonly string[], closed: boolean): Promise<number> {
  if (!existsSync(SEARCH_INDEX_FILE)) return 0;
  const { getSearchIndex } = await import('../../searchIndex/searchIndexRuntime.js');
  return getSearchIndex()?.store.markClosed(componentName, keys, closed) ?? 0;
}

/**
 * Once: marks closed every indexed job whose page was found gone (404 or 410) before page checks marked them as they
 * went. Walks the index in chunks, yielding between them.
 */
export async function backfillClosedJobs(): Promise<number> {
  const marker = markerFile('closed-jobs-backfill');
  if (existsSync(marker) || !existsSync(SEARCH_INDEX_FILE)) return 0;
  const { getSearchIndex } = await import('../../searchIndex/searchIndexRuntime.js');
  const { isClosedJobPage } = await import('../core/pageSignals/PageSignalsStore.js');
  const store = getSearchIndex()?.store;
  if (!store) return 0;
  const page = store.db.prepare('SELECT rid, component_id, job_key, url FROM jobs WHERE rid > ? ORDER BY rid LIMIT ?');
  let after = 0;
  let marked = 0;
  for (;;) {
    const rows = page.all(after, 20_000) as Array<{ rid: number; component_id: number; job_key: string; url: string | null }>;
    if (rows.length === 0) break;
    after = rows[rows.length - 1].rid;
    const closed = new Map<string, string[]>();
    for (const row of rows) {
      const url = row.url ?? (row.job_key.startsWith('url:') ? row.job_key.slice(4) : '');
      const component = store.componentNameOf(row.component_id);
      if (component && isClosedJobPage(url)) closed.set(component, [...(closed.get(component) ?? []), row.job_key]);
    }
    for (const [component, keys] of closed) marked += store.markClosed(component, keys, true);
    await yieldToEventLoop();
  }
  mkdirSync(MARKER_DIR, { recursive: true });
  writeFileSync(marker, `${new Date().toISOString()} marked ${marked}\n`);
  console.log(`[SourcePurge] Marked ${marked} indexed job(s) closed: their pages were gone at the last page check.`);
  return marked;
}

/** Deletes these jobs from the search index and the jobs DB; returns how many DB rows went. */
export async function removeJobs(componentName: string, keys: readonly string[]): Promise<number> {
  let removed = 0;
  for (let start = 0; start < keys.length; start += CHUNK) {
    const chunk = keys.slice(start, start + CHUNK);
    await removeFromIndex(componentName, chunk);
    removed += deleteScrapedJobRows(componentName, chunk);
    await yieldToEventLoop();
  }
  return removed;
}

async function removeCachedPages(componentName: string): Promise<number> {
  let removed = 0;
  for (;;) {
    const changes = deleteScraperHttpCacheRowsForSource(componentName, CHUNK);
    removed += changes;
    if (changes < CHUNK) return removed;
    await yieldToEventLoop();
  }
}

function markerFile(ruleId: string): string {
  return path.join(MARKER_DIR, `${ruleId}.done`);
}

/** Jobs a source that must stay current no longer lists (UNLIST_WHEN_UNSEEN_MS). */
export async function removeUnlistedJobs(componentName: string): Promise<number> {
  const unseenForMs = UNLIST_WHEN_UNSEEN_MS[componentName];
  if (!unseenForMs) return 0;
  const keys = selectUnlistedJobKeys(componentName, unseenForMs);
  if (keys.length === 0) return 0;
  const removed = await removeJobs(componentName, keys);
  console.log(`[SourcePurge] ${componentName}: removed ${removed} posting(s) it stopped listing (its terms require current listings).`);
  return removed;
}

/**
 * Keys of stored copies of one posting beyond the first (the copy seen most recently stays; on a tie, the first address
 * in sort order), by the posting key given. Jobs without a key are never copies.
 */
export function extraCopies(rows: ReadonlyArray<{ jobKey: string; sourceUrl: string; seenMs: number; key: string | null }>): string[] {
  const kept = new Map<string, { jobKey: string; sourceUrl: string; seenMs: number }>();
  const extra: string[] = [];
  for (const row of rows) {
    if (!row.key) continue;
    const current = kept.get(row.key);
    if (!current) {
      kept.set(row.key, row);
    } else if (row.seenMs > current.seenMs || (row.seenMs === current.seenMs && row.sourceUrl < current.sourceUrl)) {
      extra.push(current.jobKey);
      kept.set(row.key, row);
    } else {
      extra.push(row.jobKey);
    }
  }
  return extra;
}

/** ADP postings stored once per career center of the same client (before the scraper kept one copy a run). */
export async function removeDuplicateAdpPostings(): Promise<number> {
  const rows = selectJobIdentities('AdpWorkforceNow').map((row) => ({ ...row, key: adpPostingKey(row.company, row.sourceUrl) }));
  const extra = extraCopies(rows);
  if (extra.length === 0) return 0;
  const removed = await removeJobs('AdpWorkforceNow', extra);
  console.log(`[SourcePurge] AdpWorkforceNow: removed ${removed} copy(ies) of postings its employers list on more than one career center.`);
  return removed;
}

export async function purgeDisallowedJobs(): Promise<void> {
  const startedAt = Date.now();
  let total = 0;

  for (const [componentName, blocked] of Object.entries(BLOCKED_SOURCES)) {
    const keys = selectScrapedJobKeys(componentName);
    const pages = await removeCachedPages(componentName);
    const legacyFiles = await deleteLegacyCacheFiles(componentName);
    deleteComponentCacheState(componentName);
    if (keys.length === 0 && pages === 0 && legacyFiles.length === 0) continue;
    const removed = await removeJobs(componentName, keys);
    total += removed;
    console.log(
      `[SourcePurge] ${componentName}: removed ${removed} job(s), ${pages} cached page(s)` +
      `${legacyFiles.length > 0 ? ` and ${legacyFiles.join(', ')}` : ''} (${blocked.kind}: ${blocked.reason}).`,
    );
  }

  for (const rule of PARTIAL_PURGE_RULES) {
    if (rule.once && existsSync(markerFile(rule.id))) continue;
    let removed = 0;
    // '*': every component's stored jobs.
    for (const component of rule.component === '*' ? selectStoredComponentNames() : [rule.component]) {
      const keys = selectScrapedJobKeys(component, rule.where);
      const here = await removeJobs(component, keys);
      removed += here;
      if (here > 0) console.log(`[SourcePurge] ${component}: removed ${here} job(s): ${rule.reason}.`);
    }
    total += removed;
    if (rule.once) {
      mkdirSync(MARKER_DIR, { recursive: true });
      writeFileSync(markerFile(rule.id), `${new Date().toISOString()} removed ${removed}\n`);
    }
  }

  // Employers we leave out: once per version of the list (2026-10-17: reading every stored posting of each source with a
  // blocked host took ~25 s of each start). Their new postings are refused as they're saved (PageSignalsStore).
  const hostsByComponent = new Map<string, string[]>();
  for (const block of EMPLOYER_BLOCKS) hostsByComponent.set(block.component, [...(hostsByComponent.get(block.component) ?? []), ...block.hosts]);
  const blocksMarker = markerFile(`employer-blocks-${createHash('sha1').update(JSON.stringify([...hostsByComponent])).digest('hex').slice(0, 12)}`);
  if (!existsSync(blocksMarker)) {
    let removedBlocked = 0;
    for (const [componentName, hosts] of hostsByComponent) {
      const keys = selectJobPagesOnHosts(componentName, hosts).map((page) => page.jobKey);
      const removed = await removeJobs(componentName, keys);
      removedBlocked += removed;
      if (removed > 0) console.log(`[SourcePurge] ${componentName}: removed ${removed} job(s) of employers we leave out (EMPLOYER_BLOCKS).`);
      await new Promise<void>((resolve) => setImmediate(resolve));
    }
    total += removedBlocked;
    mkdirSync(MARKER_DIR, { recursive: true });
    writeFileSync(blocksMarker, `${new Date().toISOString()} removed ${removedBlocked}\n`);
  }

  for (const componentName of Object.keys(UNLIST_WHEN_UNSEEN_MS)) {
    total += await removeUnlistedJobs(componentName);
  }

  total += await removeDuplicateAdpPostings();

  if (total > 0) console.log(`[SourcePurge] Removed ${total} job(s) in ${((Date.now() - startedAt) / 1000).toFixed(1)}s.`);
}
